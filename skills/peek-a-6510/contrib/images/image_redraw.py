"""Contributed tools to redraw the main subject of a photo. Not part of the peek6510 library.

A subject that is only 20 pixels wide cannot be sharp when it is scaled down. Trace it instead:
`grid` shows where its corners are, `draw` fills the shapes, `stamp` places small details pixel by
pixel, and `glow` makes a sky that has the clouds and branches of the photo.

All coordinates are pixels of the photo, so the crop can change later.
Guide: references/image-redraw.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

# First, because it installs numpy in a pysess session.
from peek6510.image import (
    COLORS,
    HEIGHT,
    PALETTE,
    WIDTH,
    Art,
    Step,
    blur,
    light_to_oklab,
    parse_colors,
    step,
    to_light,
    to_oklab,
)

# isort: split
import numpy as np
from PIL import Image, ImageDraw

Point = tuple[float, float]
Shape = tuple[str, Sequence[Point]]  # hex color, corners

COOL = (-0.02, -0.09)  # hues for `glow`: use the cool or the warm ramp of `ramps`
WARM = (0.06, 0.03)


class View:
    """A 16:10 part of a photo: `x`, `y` is the top left corner, all in pixels of the photo."""

    def __init__(self, photo: str | Path, x: float, y: float, width: float) -> None:
        self.photo, self.x, self.y, self.scale = Path(photo), x, y, WIDTH / width
        with Image.open(photo) as im:
            box = [round(v) for v in (x, y, x + width, y + width / 1.6)]
            if min(box) < 0 or box[2] > im.width or box[3] > im.height:
                raise ValueError(f"{box} is outside the photo, {im.width}x{im.height}")
            self.image = load_part(im.convert("RGB").crop((box[0], box[1], box[2], box[3])))

    def at(self, x: float, y: float) -> Point:
        """Photo pixel to C64 pixel, which is twice as wide as high."""
        return (x - self.x) * self.scale, (y - self.y) * 2 * self.scale

    def inside(self, points: Sequence[Point]) -> np.ndarray:
        """Mask of the C64 pixels whose center is inside the shape: hard edges, no blur."""
        y, x = np.indices((HEIGHT, WIDTH)) + 0.5
        corners = [self.at(*p) for p in points]
        mask = np.zeros((HEIGHT, WIDTH), bool)
        for (x1, y1), (x2, y2) in zip(corners, [*corners[1:], corners[0]], strict=True):
            if y1 != y2:
                mask ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
        return mask


def load_part(part: Image.Image) -> np.ndarray:
    """Like `image.load`, for a picture in memory."""
    small = part.resize((2 * WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    light = to_light(to_oklab(np.asarray(small)))
    return light_to_oklab((light[:, ::2] + light[:, 1::2]) / 2)


def grid(
    photo: str | Path, box: tuple[int, int, int, int], path: str | Path, every: int = 0
) -> None:
    """Save a part of the photo enlarged, with lines labeled in photo pixels, to read corners."""
    x0, y0, x1, y1 = box
    zoom = max(1, 1800 // max(x1 - x0, y1 - y0))
    every = every or max(5, round((x1 - x0) / 10 / 5) * 5)
    with Image.open(photo) as im:
        size = ((x1 - x0) * zoom, (y1 - y0) * zoom)
        out = im.convert("RGB").crop(box).resize(size, Image.Resampling.BICUBIC)
    draw_on = ImageDraw.Draw(out)
    for x in range(-(-x0 // every) * every, x1, every):
        draw_on.line([((x - x0) * zoom, 0), ((x - x0) * zoom, size[1])], fill=(255, 0, 255))
        draw_on.text(((x - x0) * zoom + 2, 2), str(x), fill="yellow")
    for y in range(-(-y0 // every) * every, y1, every):
        draw_on.line([(0, (y - y0) * zoom), (size[0], (y - y0) * zoom)], fill=(255, 0, 255))
        draw_on.text((2, (y - y0) * zoom + 2), str(y), fill="yellow")
    out.save(path)


def suggest(view: View, points: Sequence[Point], count: int = 3) -> str:
    """The C64 colors nearest to the middle color of the photo in a shape, best first."""
    mask = view.inside(points)
    if not mask.any():
        raise ValueError("The shape is outside the view, or smaller than a pixel")
    middle = np.median(view.image[mask], 0) * [1, 2, 2]  # photos are paler than the C64
    order = ((COLORS - middle) ** 2 * [1, 2, 2]).sum(-1).argsort()
    return "".join(f"{c:X}" for c in order[:count])


def preview(view: View, shapes: Sequence[Shape], path: str | Path) -> None:
    """Save the outlines of the shapes on the photo, to check the corners."""
    with Image.open(view.photo) as im:
        out = im.convert("RGB")
    draw_on = ImageDraw.Draw(out)
    for color, points in shapes:
        rgb = tuple(int(v) for v in PALETTE[parse_colors(color)[0]])
        draw_on.polygon(list(points), outline=rgb, width=max(1, out.width // 800))
    x, y = zip(*(p for _, points in shapes for p in points), strict=True)
    out = out.crop((int(min(x)) - 20, int(min(y)) - 20, int(max(x)) + 20, int(max(y)) + 20))
    zoom = max(1, 1300 // max(out.size))
    out.resize((out.width * zoom, out.height * zoom), Image.Resampling.NEAREST).save(path)


def draw(view: View, shapes: Sequence[Shape], fade: tuple[float, float] | None = None) -> Step:
    """Step after the dithering: fill shapes in this order, with a black line around them all.

    `fade`: photo rows, from where the branches of the photo cover the drawing to where it ends."""
    filled = [(parse_colors(color)[0], view.inside(points)) for color, points in shapes]
    body = np.logical_or.reduce([mask for _, mask in filled])
    y, x = np.indices((HEIGHT, WIDTH))
    depth = np.zeros((HEIGHT, 1))
    if fade:
        top, bottom = (view.at(0, row)[1] for row in fade)
        depth = np.clip((y[:, :1] - top) / (bottom - top), 0, 1)
    bright = view.image[..., 0]
    branch = (depth > 0) & (bright - blur(bright, 2.5) < 0.05 * depth - 0.038)
    seen = ~branch & ((depth < 0.6) | ((x + y) % 2 == 0) & (depth < 0.85))

    @step
    def drawing(art: Art) -> np.ndarray:
        out = art.pixels.copy()
        near = body & seen
        line = near.copy()
        line[:, 1:] |= near[:, :-1]
        line[:, :-1] |= near[:, 1:]
        line[1:] |= near[:-1]
        out[line & (depth <= 0)] = 0
        out[body & branch & (depth < 0.75)] = 0
        for color, mask in filled:
            out[mask & seen] = color
        return out

    return drawing


def stamp(view: View, *stamps: tuple[float, float, str]) -> Step:
    """Step after the dithering: place small pixel drawings, each `(x, y, rows)`.

    `rows` are hex colors, one per pixel, separated by spaces; `.` keeps what is there. `x`, `y`
    is the photo pixel of the top left corner."""
    places = []
    for x, y, text in stamps:
        left, top = (int(np.floor(v + 0.5)) for v in view.at(x, y))
        for r, row in enumerate(text.split()):
            places += [(top + r, left + c, int(v, 16)) for c, v in enumerate(row) if v != "."]
    places = [p for p in places if 0 <= p[0] < HEIGHT and 0 <= p[1] < WIDTH]

    @step
    def details(art: Art) -> np.ndarray:
        out = art.pixels.copy()
        for row, column, color in places:
            out[row, column] = color
        return out

    return details


def glow(
    view: View,
    skyline: Sequence[Point],
    clear: tuple[float, float],
    top: float = 0.1,
    horizon: float = 0.45,
    hue: tuple[float, float] = COOL,
    sun: tuple[float, float, int] | None = None,
    disc: tuple[float, float] = (1.0, 0.8),
    ground: float | None = None,
) -> Step:
    """Step before the dithering: a new sky that fades into the photo, without a cut edge.

    Clouds stay as lighter and darker bands, and branches as dark shapes in front.
    `skyline`: rough points from left to right where the sky ends. `clear`: photo columns, from
    and to, without trees, to measure the sky. `top`, `horizon`: brightness 0..1. `sun`: photo x
    and y and radius in C64 rows, or None; `disc`: its brightness at the top and the bottom.
    `ground`: photo row where `horizon` is reached, by default the lowest point of the skyline."""
    y, x = np.indices((HEIGHT, WIDTH))
    first, last = skyline[0], skyline[-1]
    above = [(first[0], view.y - 999), *skyline, (last[0], view.y - 999)]
    region = view.inside(above).astype(float)
    weight = np.where(region > 0, np.clip(2 * np.clip(blur(region, 7), 0, 1) - 0.6, 0, 1), 0)
    bright = view.image[..., 0]
    a, b = (int(np.clip(view.at(c, 0)[0], 0, WIDTH)) for c in clear)
    level = np.percentile(bright[:, a:b], 70, axis=1)[:, None]
    ratio = bright / np.maximum(blur(np.repeat(level, 9, 1), 6)[:, 4:5], 0.05)
    branches = np.clip((ratio - 0.62) / 0.26, 0, 1)
    clouds = blur(ratio, 1.5) - 1

    low = view.at(0, max(p[1] for p in skyline) if ground is None else ground)[1]
    sky = top + (horizon - top) * np.clip(y / low, 0, 1.1) ** 1.5
    sky = sky + 0.55 * np.clip(clouds, -0.25, 0.25)
    if sun:
        cx, cy = view.at(sun[0], sun[1])
        far = np.hypot(2 * (x - round(cx)), y - round(cy)) / sun[2]
        sky = sky + 0.22 * np.exp(-2.2 * np.clip(far - 1, 0, None))
        down = (y - round(cy) + sun[2]) / (2 * sun[2])
        face = disc[0] * (1 - down) + disc[1] * down + 0.8 * np.clip(clouds, -0.2, 0.1)
        slit = (down > 0.5) & (y % 9 < 9 * (down - 0.42))
        sky = np.where((far < 1) & ~slit, face, sky)
    sky = np.clip(sky, 0, 1) * branches

    @step
    def new_sky(art: Art) -> np.ndarray:
        out = art.image.copy()
        out[..., 0] = weight * sky + (1 - weight) * out[..., 0]
        out[weight > 0.35, 1:] = hue
        return out

    return new_sky
