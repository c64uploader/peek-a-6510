"""Contributed looks for images. Not part of the peek6510 library: an example that uses it.

Copy this file and change it. Only `peek6510.image` is imported, and nothing imports this file.

    import image_looks
    image_looks.neon("face.png").save("face.prg")

How steps work: references/image.md.
"""

from __future__ import annotations

from collections.abc import Sequence

# First, because it installs numpy in a pysess session.
from peek6510.image import (
    HEIGHT,
    WIDTH,
    Art,
    blur,
    checker,
    parse_colors,
    pick,
    ramps,
    smooth,
    step,
    stretch,
    tone,
)

# isort: split
import numpy as np


@step
def simplify(art: Art, amount: float = 0.6) -> np.ndarray:
    """Merge texture into flat brush planes with sharp edges (Kuwahara filter).

    `amount`: 0 keeps the brightness as it is, 1 leaves only the planes."""
    ry, rx = 3, 2
    p = np.pad(art.image, ((ry, ry), (rx, rx), (0, 0)), mode="edge")
    window = np.lib.stride_tricks.sliding_window_view(p, (ry + 1, rx + 1), axis=(0, 1))
    mean, spread = window.mean((-1, -2)), window.var((-1, -2)).sum(-1)
    corners = [(y, x) for y in (0, ry) for x in (0, rx)]
    means = np.stack([mean[y : y + HEIGHT, x : x + WIDTH] for y, x in corners])
    calmest = np.stack([spread[y : y + HEIGHT, x : x + WIDTH] for y, x in corners]).argmin(0)
    flat = np.take_along_axis(means, calmest[None, ..., None], 0)[0]
    bright = art.image[..., 0]
    planes = amount * flat[..., 0] + (1 - amount) * bright
    planes += 0.5 * (bright - blur(bright, 1.2))  # small features, such as eyes
    return np.dstack([planes, blur(flat[..., 1], 1), blur(flat[..., 2], 1)])


@step
def relight(art: Art, punch: float = 0.8, share: float = 0.5, white: float = 0.07) -> np.ndarray:
    """Exaggerate light and shadow, and share out the brightness levels. The mask does not count.

    `punch`: local contrast. `share`: 0 keeps the levels, 1 gives every level the same area.
    `white`: part of the picture that gets full brightness."""
    bright = stretch(art.image[..., 0])
    t = bright + punch * (0.45 * (bright - blur(bright, 3)) + 0.3 * (bright - blur(bright, 12)))
    t = np.clip(t, 0, 1)
    solid = t < 0.07
    counts = ~solid & ~art.mask if art.has_mask else ~solid
    if counts.any():
        rank = np.searchsorted(np.sort(t[counts]), t) / counts.sum()
        t = (1 - share) * t + share * rank**1.25
        t = np.clip(t / max(np.quantile(t[counts], 1 - white), 1e-6), 0, 1)
    return np.dstack([np.where(solid, 0, t), art.image[..., 1:]])


@step
def ink(art: Art, strength: float = 1.0) -> np.ndarray:
    """Draw thin dark lines, such as eyelids, in solid black."""
    bright = art.image[..., 0]
    line = blur(bright, 0.7) - blur(bright, 1.8) < -0.06 / max(strength, 1e-6)
    return np.dstack([np.where(line & (bright < 0.6), 0, bright), art.image[..., 1:]])


@step
def backdrop(art: Art, islands: float = 0.1) -> np.ndarray:
    """Mask the calm area that touches the top; empty if there is none. Put it first.

    Works on plain backgrounds only. `islands`: parts of the subject smaller than this share of
    the largest one are removed."""
    even = smooth(np.dstack([stretch(art.image[..., 0]), art.image[..., 1:]]), 0.1)
    slope = np.hypot(*np.gradient(blur(even[..., 0], 0.6)))
    border = np.zeros((HEIGHT, WIDTH), bool)
    border[:3] = border[:55, :3] = border[:55, -3:] = True
    color = np.median(even[border], 0)
    reach = 0.09 if color[0] < 0.3 else 0.2
    near = ((even - color) ** 2 * [1, 3, 3]).sum(-1) < reach**2
    parts = _parts(near & (slope < 0.035))
    mask = np.isin(parts, np.unique(parts[border & (parts >= 0)]))
    mask = blur(mask.astype(float), 1.3) > 0.5  # a clean outline
    if mask.mean() < 0.12:
        return np.zeros_like(mask)
    subject = _parts(~mask)
    names, sizes = np.unique(subject[subject >= 0], return_counts=True)
    if len(sizes):
        mask |= np.isin(subject, names[sizes < islands * sizes.max()])
    return mask


@step
def sunset(
    art: Art,
    sky: str | Sequence[int] = "064A7",
    sun: str | Sequence[int] = "7A",
    place: tuple[int, int, int] | None = None,
) -> np.ndarray:
    """Paint a striped sky and a large sun over the mask.

    `sky`: colors from the top down. `sun`: its top and bottom color. `place`: center x, y and
    radius in rows; by default partly behind the subject."""
    if not art.mask.any():
        return art.pixels
    y, x = np.indices((HEIGHT, WIDTH))
    line = np.where(y % 2, 1, -1)
    last = len(parse_colors(sky)) - 1
    air = pick(sky, last * np.clip(y / HEIGHT * 0.95 - 0.05, 0, 1) + 0.45 * line)
    cx, cy, radius = place or _sun_place(art.mask)
    down = (y - cy + radius) / (2 * radius)  # 0 at the top of the sun, 1 at the bottom
    disc = pick(sun, (down + 0.16 * line > 0.5).astype(float))
    slit = (down > 0.5) & (y % 9 < 9 * (down - 0.42))
    disc = np.where(slit, pick(sky, last * np.clip(y / HEIGHT * 0.6, 0, 1)), disc)
    scene = np.where(np.hypot(2 * (x - cx), y - cy) < radius, disc, air)
    return np.where(art.mask, scene, art.pixels)


@step
def outline(art: Art, color: int = 0, width: float = 1.0) -> np.ndarray:
    """Draw a line around the subject, on the edge of the mask."""
    edge = art.mask & (blur(art.mask.astype(float), 0.9 * width) < 0.72)
    return np.where(edge, color, art.pixels)


def _sun_place(mask: np.ndarray) -> tuple[int, int, int]:
    """The largest sun of which the subject hides about a third."""
    y, x = np.indices((HEIGHT, WIDTH))
    y, x, free = y[::2, ::2], x[::2, ::2], mask[::2, ::2]
    best, found = -np.inf, (WIDTH // 2, HEIGHT // 2, 48)
    for radius in (64, 48, 40):
        for cy in range(radius + 6, 150 - radius // 2, 8):
            for cx in range(radius // 2 + 4, WIDTH - radius // 2 - 3, 8):  # sides on cell edges
                seen = free[np.hypot(2 * (x - cx), y - cy) < radius].mean()
                score = radius / 64 - 2.5 * abs(seen - 0.65)
                if score > best:
                    best, found = score, (cx, cy, radius)
    return found


def _parts(mask: np.ndarray) -> np.ndarray:
    """A number for every connected part of `mask`, -1 outside."""
    none = mask.size
    label = np.where(mask, np.arange(none).reshape(mask.shape), none)
    while True:
        p = np.pad(label, 1, constant_values=none)
        low = np.minimum.reduce([label, p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
        low = np.where(mask, low, none)
        # Every label is the number of a pixel in the same part: jump to the label of that pixel.
        low = np.append(low.ravel(), none)[low]
        if np.array_equal(low, label):
            return np.where(mask, label, -1)
        label = low


classic = tone | checker
comb = tone | checker(row=0.7, teeth=2.5)

poster = backdrop | simplify | relight | ink  # unfinished: add colors and a background
natural = poster | ramps("098A71", "06E31", "095D1") | sunset("06E3", "17") | outline
neon = poster | ramps("064A71", "06E31", "06E3D1") | sunset("064A7", "7A") | outline
fire = poster | ramps("028A71", "064A71", "09871") | sunset("0928A7", "7A") | outline
ice = poster | ramps("064EF1", "06E3D1", "0BE31") | sunset("06E3D", "13") | outline
