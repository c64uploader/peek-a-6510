"""Turn an image into a C64 multicolor bitmap with a look: steps joined by `|`.

    look = tone(saturation=2.5) | checker
    look("face.png").save("face.prg")

A step is a function that gets an `Art` and returns a new image, mask or pixels:

    @step
    def darker(art, amount=0.2):
        return art.image * [1 - amount, 1, 1]

This module has the framework and the basic steps `tone`, `checker` and `ramps`. Import the rest
when you need it: `looks` (ready-made looks and more steps), `redraw` (trace the main subject of a
photo) and `nano_banana` (new pictures from Google's image model). Guide: references/image.md.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

from .._deps import require

require("image")
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageOps  # noqa: E402

WIDTH, HEIGHT = 160, 200  # pixels are twice as wide as high

# VICE's pepto-pal: calmer than colodore, and closer to how scene artists show their work.
PALETTE = np.frombuffer(
    bytes.fromhex(
        "000000 ffffff 68372b 70a4b2 6f3d86 588d43 352879 b8c76f "
        "6f4f25 433900 9a6759 444444 6c6c6c 9ad284 6c5eb5 959595"
    ),
    np.uint8,
).reshape(16, 3)

_SETS = np.array(list(combinations(range(16), 4)))  # every choice of 4 colors for a cell
_PAIRS = np.array(list(combinations(range(16), 2)))


_LMS = np.array(
    [
        [0.4122214708, 0.5363325363, 0.0514459929],
        [0.2119034982, 0.6806995451, 0.1073969566],
        [0.0883024619, 0.2817188376, 0.6299787005],
    ]
)
_LAB = np.array(
    [
        [0.2104542553, 0.7936177850, -0.0040720468],
        [1.9779984951, -2.4285922050, 0.4505937099],
        [0.0259040371, 0.7827717662, -0.8086757660],
    ]
)


def to_oklab(rgb: np.ndarray) -> np.ndarray:
    """sRGB 0..255 to Oklab: brightness 0..1, then two hue axes around 0."""
    s = np.asarray(rgb) / 255
    return light_to_oklab(np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4))


def light_to_oklab(light: np.ndarray) -> np.ndarray:
    """Linear light to Oklab. Colors that the eye blends must be averaged as light."""
    return np.cbrt(np.clip(light, 0, None) @ _LMS.T) @ _LAB.T


def to_light(oklab: np.ndarray) -> np.ndarray:
    """Oklab to linear light, the inverse of `light_to_oklab`."""
    return (oklab @ np.linalg.inv(_LAB).T) ** 3 @ np.linalg.inv(_LMS).T


COLORS = to_oklab(PALETTE)  # 16x3


def load(path: str | Path, focus: tuple[float, float] = (0.5, 0.5)) -> np.ndarray:
    """Read an image, crop it to 16:10 and scale it: 200x160x3 Oklab.

    `focus` is the part to keep when cropping: (0.5, 0) keeps the top of a portrait.
    """
    with Image.open(path) as im:
        rgba = ImageOps.exif_transpose(im).convert("RGBA")
    flat = Image.new("RGBA", rgba.size, "black")
    flat.alpha_composite(rgba)
    size = (2 * WIDTH, HEIGHT)
    fit = ImageOps.fit(flat.convert("RGB"), size, Image.Resampling.LANCZOS, centering=focus)
    light = to_light(to_oklab(np.asarray(fit)))
    return light_to_oklab((light[:, ::2] + light[:, 1::2]) / 2)


def blur(a: np.ndarray, radius: float) -> np.ndarray:
    """Gaussian blur of a 2D array."""
    n = int(np.ceil(3 * radius))
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / radius) ** 2)
    k /= k.sum()
    p = np.pad(a, n, mode="edge")
    p = np.apply_along_axis(np.convolve, 0, p, k, "valid")
    return np.apply_along_axis(np.convolve, 1, p, k, "valid")


def smooth(image: np.ndarray, edge: float = 0.07) -> np.ndarray:
    """Remove fine texture but keep edges stronger than about `edge` (bilateral filter)."""
    n = 3
    p = np.pad(image, ((n, n), (n, n), (0, 0)), mode="edge")
    h, w = image.shape[:2]
    total, weight = np.zeros_like(image), np.zeros((h, w))
    for dy in range(-n, n + 1):
        for dx in range(-n, n + 1):
            q = p[n + dy : n + dy + h, n + dx : n + dx + w]
            near = (dy * dy / 4 + dx * dx) / 2.25
            k = np.exp(-near - ((q - image) ** 2).sum(-1) / (2 * edge * edge))
            total += k[..., None] * q
            weight += k
    return total / weight[..., None]


def _cells(a: np.ndarray) -> np.ndarray:
    """200x160xN to 1000 cells x 32 pixels x N."""
    return a.reshape(25, 8, 40, 4, -1).transpose(0, 2, 1, 3, 4).reshape(1000, 32, -1)


def _score_sets(cost: np.ndarray) -> np.ndarray:
    """Error of every cell with every set of 4 colors (1000x1820), if each pixel takes the best
    pair of the set. `cost`: 200x160x120, by `_PAIRS`.

    Sets that share 3 colors share most of the work. That is 8 times faster than one by one."""
    by_pair = np.ascontiguousarray(_cells(cost).transpose(2, 0, 1), np.float32)
    pair = {(int(a), int(b)): c for (a, b), c in zip(_PAIRS, by_pair, strict=True)}
    out = np.empty((len(_SETS), 1000), np.float32)
    best3, best4 = np.empty_like(by_pair[0]), np.empty_like(by_pair[0])
    n = 0
    for i, j, k in combinations(range(16), 3):  # the order of _SETS
        np.minimum(pair[i, j], pair[i, k], out=best3)
        np.minimum(best3, pair[j, k], out=best3)
        for m in range(k + 1, 16):
            np.minimum(best3, pair[i, m], out=best4)
            np.minimum(best4, pair[j, m], out=best4)
            np.minimum(best4, pair[k, m], out=best4)
            best4.sum(1, out=out[n])
            n += 1
    return out.T


def cell_colors(cost: np.ndarray) -> np.ndarray:
    """The colors that every pixel may use: 200x160x16 bool.

    `cost` says how bad each color is for each pixel (200x160x16), such as from `distance`. A 4x8
    cell can have 4 colors, one of them the same everywhere. This tries all 1820 sets per cell."""
    cost = np.minimum(cost, 1e3).astype(np.float32)
    a, b = _PAIRS.T
    scores = _score_sets(np.minimum(cost[..., a], cost[..., b]))
    having = [np.flatnonzero(np.equal(_SETS, c).any(1)) for c in range(16)]
    shared = min(having, key=lambda sets: scores[:, sets].min(1).sum())
    chosen = _SETS[shared[scores[:, shared].argmin(1)]]
    usable = np.zeros((1000, 16), bool)
    usable[np.arange(1000)[:, None], chosen] = True
    return usable.reshape(25, 40, 16).repeat(8, 0).repeat(4, 1)


def distance(image: np.ndarray, chroma: float = 2.0) -> np.ndarray:
    """Squared difference of every pixel to every color. `chroma` is the weight of hue."""
    return ((image[..., None, :] - COLORS) ** 2 * [1, chroma, chroma]).sum(-1)


def nearest(cost: np.ndarray, usable: np.ndarray | None = None) -> np.ndarray:
    """The cheapest color of each pixel, by default of those from `cell_colors(cost)`."""
    usable = cell_colors(cost) if usable is None else usable
    return np.where(usable, cost, np.inf).argmin(-1)


def remove_strays(pixels: np.ndarray, cost: np.ndarray, passes: int = 2) -> np.ndarray:
    """Give pixels that differ from all 8 neighbors a neighbor's color, unless it fits badly."""
    around = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    for i in range(passes):
        p = np.pad(pixels, 1, mode="edge")
        near = np.stack(
            [p[1 + dy : 1 + dy + HEIGHT, 1 + dx : 1 + dx + WIDTH] for dy, dx in around], -1
        )
        near_cost = np.take_along_axis(cost, near, -1)
        best = np.take_along_axis(near, near_cost.argmin(-1)[..., None], -1)[..., 0]
        own = np.take_along_axis(cost, pixels[..., None], -1)[..., 0]
        stray = (near != pixels[..., None]).all(-1) & (near_cost.min(-1) < own + 0.02)
        stray[i % 2 :: 2] = False  # every other row, so that two neighbors do not swap
        pixels = np.where(stray, best, pixels)
    return pixels


class Art:
    """The work in progress that goes through the steps. Do not change it: return a new array.

    What a step returns tells what it is:
        image   200x160x3 float: Oklab, brightness 0..1 and two hue axes around 0
        mask    200x160 bool: the part that later steps paint over, such as the background
        pixels  200x160 int: color numbers; may break the color rules, they are fitted at the end
    """

    def __init__(
        self,
        image: np.ndarray,
        mask: np.ndarray | None = None,
        pixels: np.ndarray | None = None,
    ) -> None:
        self.image, self._mask, self._pixels = image, mask, pixels

    @property
    def mask(self) -> np.ndarray:
        if self._mask is None:
            raise LookupError("No mask yet: put a step that returns one before")
        return self._mask

    @property
    def has_mask(self) -> bool:
        return self._mask is not None

    @property
    def pixels(self) -> np.ndarray:
        if self._pixels is None:
            raise LookupError("No pixels yet: put a step such as `checker` or `ramps` before")
        return self._pixels

    def after(self, result: Any) -> Art:
        """The art with the result of a step in place."""
        a = np.asarray(result)
        if a.shape == (HEIGHT, WIDTH, 3) and np.issubdtype(a.dtype, np.floating):
            return Art(a, self._mask, self._pixels)
        if a.shape == (HEIGHT, WIDTH) and a.dtype == bool:
            return Art(self.image, a, self._pixels)
        if a.shape == (HEIGHT, WIDTH) and np.issubdtype(a.dtype, np.integer):
            return Art(self.image, self._mask, a)
        raise TypeError(
            "expected an image (200x160x3 float), a mask (200x160 bool) or pixels (200x160 int), "
            f"got {type(result).__name__} {a.shape} {a.dtype}"
        )


class Look:
    """Steps joined by `|`. Call it with a file name, or with an image from `load`."""

    def __init__(self, *steps: Step) -> None:
        self.steps = steps

    def __or__(self, other: Look | Callable[..., Any]) -> Look:
        return Look(*self.steps, *_look(other).steps)

    def __ror__(self, other: Callable[..., Any]) -> Look:
        return _look(other) | self

    def __call__(self, source: str | Path | np.ndarray) -> Picture:
        return fit(self.run(source).pixels)

    def run(self, source: str | Path | np.ndarray) -> Art:
        """The art after the last step, to look at a mask or at an unfinished look."""
        image = source if isinstance(source, np.ndarray) else load(source)
        if image.shape != (HEIGHT, WIDTH, 3):
            raise ValueError(f"Expected a 200x160x3 image, got {image.shape}")
        art = Art(image)
        for s in self.steps:
            try:
                art = art.after(s.function(art, *s.args, **s.options))
            except Exception as e:
                e.add_note(f"in step {s!r} of {self!r}")
                raise
        return art

    def __repr__(self) -> str:
        return " | ".join(map(repr, self.steps))


class Step:
    """A function `(art, ...) -> image, mask or pixels`. Call it to set its options."""

    def __init__(self, function: Callable[..., Any], *args: Any, **options: Any) -> None:
        inspect.signature(function).bind(None, *args, **options)  # a wrong option fails here
        self.function, self.args, self.options = function, args, options
        functools.update_wrapper(self, function)

    def __call__(self, *args: Any, **options: Any) -> Step:
        return Step(self.function, *(args or self.args), **{**self.options, **options})

    def __or__(self, other: Look | Callable[..., Any]) -> Look:
        return Look(self) | other

    def run(self, source: str | Path | np.ndarray) -> Art:
        """The art after only this step, such as `tone.run("face.png").image`."""
        return Look(self).run(source)

    def __ror__(self, other: Callable[..., Any]) -> Look:
        return _look(other) | self

    def __repr__(self) -> str:
        options = [*map(repr, self.args), *(f"{k}={v!r}" for k, v in self.options.items())]
        name = getattr(self.function, "__name__", repr(self.function))
        return f"{name}({', '.join(options)})" if options else name


def step(function: Callable[..., Any]) -> Step:
    """Decorator that makes a step. All options need defaults, so that `| name |` works."""
    return Step(function)


def _look(x: Look | Callable[..., Any]) -> Look:
    if isinstance(x, Look):
        return x
    return Look(x if isinstance(x, Step) else Step(x))


@step
def tone(
    art: Art,
    saturation: float = 2.0,
    contrast: float = 0.8,
    texture: float = 0.8,
    black: float = 0.12,
    gamma: float = 1.12,
) -> np.ndarray:
    """Exaggerate like an artist. Stretches brightness to the full range first.

    `texture`: how much fine detail stays, 0..1. `contrast`: local contrast that models shapes.
    `black`: everything darker becomes solid black. `gamma`: above 1 darkens the middle."""
    out = art.image.copy()
    out[..., 0] = stretch(out[..., 0], 99.5)
    base = smooth(out)
    out = base + texture * (out - base)
    bright = out[..., 0] + contrast * (out[..., 0] - blur(out[..., 0], 3))
    out[..., 0] = np.clip((bright - black) / (1 - black), 0, 1) ** gamma
    out[..., 1:] *= saturation
    return out


@step
def checker(
    art: Art,
    row: float = 0.35,
    teeth: float = 3.0,
    wobble: float = 0.7,
    chroma: float = 2.0,
    clean: int = 2,
    seed: int = 64,
) -> np.ndarray:
    """Flat shades of the nearest colors, with a pattern only where two shades meet.

    `row`: 0 = checkerboard, 1 = horizontal teeth. `teeth`: their length in pixels. `wobble`: how
    irregular they are, 0..1. `chroma`: weight of hue. `clean`: passes that remove stray pixels.
    `seed`: selects the random variation of `wobble`."""
    image = art.image
    y, x = np.indices((HEIGHT, WIDTH))
    side = row * np.where(y % 2, 1, -1) + (1 - row) * np.where((x + y) % 2, 1, -1)
    # A nudge moves a seam by nudge / slope pixels, so scale it by the slope.
    gy, gx = np.gradient(blur(image[..., 0], 1))
    slope = blur(np.hypot(gx, gy / 2), 1)
    nudge = np.clip(teeth * slope, 0.015, 0.11) * hand(wobble, seed) * side
    nudged = image.copy()
    nudged[..., 0] += np.where(image[..., 0] > 0.02, nudge, 0)  # black stays solid
    cost = distance(nudged, chroma)
    usable = cell_colors(cost)
    plain = np.where(usable, distance(image, chroma), np.inf)
    return remove_strays(nearest(cost, usable), plain, clean)


@step
def ramps(
    art: Art,
    warm: str | Sequence[int] = "098A71",
    cool: str | Sequence[int] | None = None,
    green: str | Sequence[int] | None = None,
    spread: float = 0.13,
    even: float = 0.6,
    wobble: float = 0.4,
    clean: int = 1,
    seed: int = 7,
) -> np.ndarray:
    """New colors: brightness picks the color from a ramp, dark to light, such as "064A71".

    The hue of the image only decides which ramp. Without `cool` or `green`, `warm` is used.
    `spread`: width of the checkerboard where two colors meet, 0..0.5. `even`: 0 = true
    brightness, 1 = every color gets the same range. `wobble`, `clean`: as in `checker`."""
    bright, a, b = np.moveaxis(art.image, -1, 0)
    y, x = np.indices((HEIGHT, WIDTH))
    nudge = spread * np.where((x + y) % 2, 1, -1) * hand(wobble, seed)

    def climb(ramp: str | Sequence[int]) -> np.ndarray:
        colors = parse_colors(ramp)
        level = np.maximum.accumulate(COLORS[colors, 0])
        true = (level - level[0]) / max(level[-1] - level[0], 1e-6)
        stops = (1 - even) * true + even * np.linspace(0, 1, len(colors))
        return pick(colors, np.interp(bright, stops, np.arange(len(colors))) + nudge)

    hue = np.arctan2(b, a)
    is_cool = (hue < -0.6) | (hue > 2.9)
    is_green = ~is_cool & (hue > 1.95) & (np.hypot(a, b) > 0.03)
    want = climb(warm)
    want = np.where(is_cool, climb(warm if cool is None else cool), want)
    want = np.where(is_green, climb(warm if green is None else green), want)
    cost = distance(COLORS[want])
    usable = cell_colors(cost)
    return remove_strays(nearest(cost, usable), np.where(usable, cost, np.inf), clean)


def parse_colors(colors: str | Sequence[int]) -> list[int]:
    """Color numbers from hex digits, such as "06E" for black, blue, light blue."""
    try:
        numbers = [int(c, 16) if isinstance(c, str) else int(c) for c in colors]
    except ValueError:
        numbers = []
    if not numbers or not all(0 <= n <= 15 for n in numbers):
        raise ValueError(f'{colors!r} is not a list of colors: use hex digits, such as "064A71"')
    return numbers


def pick(colors: str | Sequence[int], place: np.ndarray) -> np.ndarray:
    """The color nearest to each place: 0 is the first color, 1 the second."""
    numbers = parse_colors(colors)
    return np.array(numbers)[np.clip(np.floor(place + 0.5), 0, len(numbers) - 1).astype(int)]


def stretch(bright: np.ndarray, top: float = 99.7) -> np.ndarray:
    """Brightness from the 2nd to the `top` percentile spread over 0..1."""
    lo, hi = np.percentile(bright, [2, top])
    return np.clip((bright - lo) / max(hi - lo, 1e-6), 0, 1)


def hand(wobble: float, seed: int) -> np.ndarray:
    """200x160 factors around 1 that change every 6 pixels, like an unsteady hand."""
    y, x = np.indices((HEIGHT, WIDTH))
    varied = np.random.default_rng(seed).uniform(1 - wobble, 1 + wobble, (HEIGHT, 27))
    return varied[y, (x + y // 2 * 5) // 6 % 27]


class ColorClash(ValueError):
    """Pixels that the hardware cannot show. `cells`: (column, row) of the 4x8 cells."""

    def __init__(self, message: str, cells: list[tuple[int, int]]) -> None:
        super().__init__(message)
        self.cells = cells


@dataclass(frozen=True)
class Picture:
    """A multicolor bitmap as the VIC-II reads it. Make one with a `Look`, `fit` or `encode`."""

    bitmap: bytes  # 8000
    screen: bytes  # 1000: colors of bit pairs 01 (high nibble) and 10
    colors: bytes  # 1000, for $D800: color of bit pair 11
    background: int  # $D021: color of bit pair 00

    @property
    def pixels(self) -> np.ndarray:
        """200x160 color numbers, a new array on each call."""
        raw = np.frombuffer(self.bitmap, np.uint8).reshape(1000, 8, 1)
        pairs = (raw >> np.array([6, 4, 2, 0])) & 3
        screen = np.frombuffer(self.screen, np.uint8)
        colors = np.frombuffer(self.colors, np.uint8) & 15
        back = np.full(1000, self.background)
        table = np.stack([back, screen >> 4, screen & 15, colors], 1)
        cells = table[np.arange(1000)[:, None, None], pairs]
        return cells.reshape(25, 40, 8, 4).transpose(0, 2, 1, 3).reshape(HEIGHT, WIDTH)

    def image(self, scale: int = 1, palette: np.ndarray = PALETTE) -> Image.Image:
        """The picture at 320x200 times `scale`."""
        rgb = np.asarray(palette)[self.pixels].astype(np.uint8)
        return Image.fromarray(rgb.repeat(scale, 0).repeat(2 * scale, 1))

    def koala(self) -> bytes:
        """Koala Painter file: load address, bitmap, screen, colors, background."""
        return b"\x00\x60" + self.bitmap + self.screen + self.colors + bytes([self.background])

    def prg(self) -> bytes:
        """A program that shows the picture on a C64."""
        code = bytes([0x78, 0xA9, self.background, 0x8D, 0x21, 0xD0])  # sei, $d021
        code += bytes([0xA9, 0, 0x8D, 0x20, 0xD0, 0xA2, 0])  # black border, ldx #0
        loop = b"".join(
            bytes([0xBD, 0x40, 0x3F + p, 0x9D, 0x00, 0x04 + p])  # screen $3f40 -> $0400
            + bytes([0xBD, 0x28, 0x43 + p, 0x9D, 0x00, 0xD8 + p])  # colors $4328 -> $d800
            for p in range(4)
        )
        code += loop + bytes([0xE8, 0xD0, 256 - (len(loop) + 3)])  # inx, bne
        for register, value in ((0x18, 0x18), (0x16, 0xD8), (0x11, 0x3B)):
            code += bytes([0xA9, value, 0x8D, register, 0xD0])
        basic = b"\x0b\x08\x0a\x00\x9e2061\x00\x00\x00"  # 10 SYS 2061
        end = 0x0801 + len(basic) + len(code)
        body = basic + code + bytes([0x4C, end & 255, end >> 8])
        return b"\x01\x08" + body.ljust(0x2000 - 0x0801, b"\x00") + self.koala()[2:]

    def save(self, path: str | Path) -> None:
        """Write by suffix: `.koa` for `.incbin`, `.prg` to run, `.png` to look at."""
        path = Path(path)
        match path.suffix.lower():
            case ".koa":
                path.write_bytes(self.koala())
            case ".prg":
                path.write_bytes(self.prg())
            case ".png":
                self.image().save(path)
            case suffix:
                raise ValueError(f"Unknown suffix {suffix!r}; expected .koa, .prg or .png")

    def diff(self, frame: Iterable[bytes | int]) -> int:
        """Number of hires pixels that differ from `Vice.frame("inner")`."""
        raw, width, height = frame
        if (width, height) != (2 * WIDTH, HEIGHT) or not isinstance(raw, bytes):
            raise ValueError(f'Frame is {width}x{height}, expected 320x200: use frame("inner")')
        shown = np.frombuffer(raw, np.uint8).reshape(HEIGHT, 2 * WIDTH)
        return int((shown != self.pixels.repeat(2, 1)).sum())


def fit(pixels: np.ndarray) -> Picture:
    """Make a `Picture` from any 200x160 color numbers. Where a cell has too many colors, the
    nearest ones replace them; `encode` raises an error instead."""
    try:
        return encode(pixels)
    except ColorClash:
        return encode(nearest(distance(COLORS[pixels])))


def _checked(pixels: np.ndarray) -> np.ndarray:
    pixels = np.asarray(pixels)
    if pixels.shape != (HEIGHT, WIDTH) or not np.issubdtype(pixels.dtype, np.integer):
        raise ValueError(f"Expected 200x160 integers, got {pixels.shape} {pixels.dtype}")
    if pixels.min() < 0 or pixels.max() > 15:
        raise ValueError("Colors must be 0..15")
    return pixels


def encode(pixels: np.ndarray, background: int | None = None) -> Picture:
    """Make a `Picture` from 200x160 color numbers, such as hand-edited `Picture.pixels`.

    Raises `ColorClash` if a cell has more than 3 colors besides the background."""
    pixels = _checked(pixels)
    cells = _cells(pixels)[..., 0]
    used = (cells[..., None] == np.arange(16)).any(1)  # 1000x16
    extra = used.sum(1)[:, None] - used  # colors besides background b
    if background is None:
        background = int(((extra > 3).sum(0) * 1000 - used.sum(0)).argmin())
    clash = [(int(n % 40), int(n // 40)) for n in np.flatnonzero(extra[:, background] > 3)]
    if clash:
        raise ColorClash(
            f"{len(clash)} cells have more than 3 colors besides background {background}, "
            f"first at (column, row) {clash[:5]}",
            clash,
        )
    bitmap, screen, colors = bytearray(), bytearray(), bytearray()
    for cell, has in zip(cells, used, strict=True):
        own = [c for c in np.flatnonzero(has).tolist() if c != background]
        code = {background: 0} | {c: i for i, c in enumerate(own, 1)}
        own += [0] * (3 - len(own))
        for r in cell.reshape(8, 4).tolist():
            bitmap.append(code[r[0]] << 6 | code[r[1]] << 4 | code[r[2]] << 2 | code[r[3]])
        screen.append(own[0] << 4 | own[1])
        colors.append(own[2])
    return Picture(bytes(bitmap), bytes(screen), bytes(colors), background)


def sheet(pictures: Mapping[str, Picture], path: str | Path, columns: int = 3) -> None:
    """Write labeled pictures to one PNG, to compare variants."""
    if not pictures:
        raise ValueError("No pictures")
    w, h = 2 * 2 * WIDTH + 8, 2 * HEIGHT + 24
    columns = min(columns, len(pictures))
    out = Image.new("RGB", (columns * w, -(-len(pictures) // columns) * h), "white")
    draw = ImageDraw.Draw(out)
    for i, (label, picture) in enumerate(pictures.items()):
        x, y = i % columns * w + 4, i // columns * h
        draw.text((x, y + 6), label, fill="black")
        out.paste(picture.image(2), (x, y + 20))
    out.save(path)
