"""Turn a PNG or JPEG into a C64 multicolor bitmap that looks drawn, not converted.

    picture = convert(tone(load("face.png")), Seams(row=0.7))
    picture.save("face.prg")

The dithering algorithm is any callable with the signature of `Method`.
Guide, parameters and how to write a method: references/images.md.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Protocol

from ._deps import require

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

Box = tuple[int, int, int, int]  # x0, y0, x1, y1 in 160x200 pixels; x1 and y1 are outside

_SETS = np.array(list(combinations(range(16), 4)))  # every choice of 4 colors for a cell
_PAIRS = np.array(list(combinations(range(16), 2)))


# --- Color -----------------------------------------------------------------------------------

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


# --- Source image ----------------------------------------------------------------------------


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


def tone(
    image: np.ndarray,
    saturation: float = 2.0,
    contrast: float = 0.8,
    texture: float = 0.8,
    black: float = 0.12,
    gamma: float = 1.12,
) -> np.ndarray:
    """Exaggerate like an artist. Stretches brightness to the full range first.

    `texture`: how much fine detail stays, 0..1. `contrast`: local contrast that models shapes.
    `black`: everything darker becomes solid black. `gamma`: above 1 darkens the middle.
    """
    out = image.copy()
    lo, hi = np.percentile(out[..., 0], [2, 99.5])
    out[..., 0] = np.clip((out[..., 0] - lo) / max(hi - lo, 1e-6), 0, 1)
    base = smooth(out)
    out = base + texture * (out - base)
    bright = out[..., 0] + contrast * (out[..., 0] - blur(out[..., 0], 3))
    out[..., 0] = np.clip((bright - black) / (1 - black), 0, 1) ** gamma
    out[..., 1:] *= saturation
    return out


# --- What the hardware allows ----------------------------------------------------------------


def _cells(a: np.ndarray) -> np.ndarray:
    """200x160xN to 1000 cells x 32 pixels x N."""
    return a.reshape(25, 8, 40, 4, -1).transpose(0, 2, 1, 3, 4).reshape(1000, 32, -1)


@dataclass(frozen=True)
class Limits:
    """The color rules for a method: 4 colors per 4x8 cell, one of them the same everywhere."""

    allowed: np.ndarray  # 200x160x16 bool: colors the caller lets each pixel have
    background: int | None = None  # the shared color, or None to pick the best

    def colors(self, scores: np.ndarray) -> np.ndarray:
        """Pick the best 4 colors per cell. `scores`: 1000 cells x 1820 sets, lower is better,
        sets in the order of `itertools.combinations(range(16), 4)`.
        Returns 200x160x16 bool: the colors each pixel can use."""
        having = {b: np.flatnonzero(np.equal(_SETS, b).any(1)) for b in range(16)}
        if self.background is None:
            b = min(having, key=lambda b: scores[:, having[b]].min(1).sum())
        else:
            b = self.background
        chosen = _SETS[having[b][scores[:, having[b]].argmin(1)]]
        usable = np.zeros((1000, 16), bool)
        usable[np.arange(1000)[:, None], chosen] = True
        return usable.reshape(25, 40, 16).repeat(8, 0).repeat(4, 1) & self.allowed

    def fit(self, cost: np.ndarray) -> np.ndarray:
        """`colors()` for a cost per pixel and color (200x160x16): tries all 1820 sets."""
        # A large finite cost, so that a cell without a perfect set still gets its least bad one.
        cells = _cells(np.where(self.allowed, cost, 1e3))
        return self.colors(np.stack([cells[:, :, s].min(-1).sum(1) for s in _SETS], 1))


def distance(image: np.ndarray, palette: np.ndarray, chroma: float = 2.0) -> np.ndarray:
    """Squared difference of every pixel to every color. `chroma` is the weight of hue."""
    return ((image[..., None, :] - palette) ** 2 * [1, chroma, chroma]).sum(-1)


def nearest(cost: np.ndarray, usable: np.ndarray) -> np.ndarray:
    """The cheapest usable color of each pixel."""
    return np.where(usable, cost, np.inf).argmin(-1)


# --- Methods ---------------------------------------------------------------------------------


class Method(Protocol):
    """A dithering algorithm: any callable from an image to 200x160 color numbers.

    `image` is 200x160x3 Oklab, `palette` 16x3 Oklab. `limits.fit()` finds colors that the
    hardware can show. Parameters are up to the method; the ones here are dataclass fields."""

    def __call__(self, image: np.ndarray, palette: np.ndarray, limits: Limits) -> np.ndarray: ...


@dataclass(frozen=True)
class Seams:
    """Flat shades with interlocked seams, the way scene artists shade.

    Rows (or a checkerboard) nudge the brightness up and down before each pixel snaps to a color.
    Only pixels near the border of two shades change, so pattern appears only there.
    """

    row: float = 0.35  # 0 = checkerboard seams, 1 = horizontal teeth
    teeth: float = 3.0  # length of the teeth in pixels
    wobble: float = 0.7  # how irregular the teeth are, 0..1
    limits: tuple[float, float] = (0.015, 0.11)  # smallest and largest nudge in brightness
    chroma: float = 2.0  # weight of hue against brightness
    clean: int = 2  # passes that remove stray pixels
    seed: int = 64

    def __call__(self, image: np.ndarray, palette: np.ndarray, limits: Limits) -> np.ndarray:
        y, x = np.indices((HEIGHT, WIDTH))
        side = self.row * np.where(y % 2, 1, -1) + (1 - self.row) * np.where((x + y) % 2, 1, -1)
        # A nudge moves a seam by nudge / slope pixels, so scale it by the slope.
        gy, gx = np.gradient(blur(image[..., 0], 1))
        slope = blur(np.hypot(gx, gy / 2), 1)
        rng = np.random.default_rng(self.seed)
        varied = rng.uniform(1 - self.wobble, 1 + self.wobble, (HEIGHT, 27))
        hand = varied[y, np.minimum((x + y // 2 * 5) // 6 % 27, 26)]
        nudged = image.copy()
        nudge = np.clip(self.teeth * slope, *self.limits) * hand * side
        nudged[..., 0] += np.where(image[..., 0] > 0.02, nudge, 0)  # black stays solid

        cost = distance(nudged, palette, self.chroma)
        usable = limits.fit(cost)
        plain = np.where(usable, distance(image, palette, self.chroma), np.inf)
        return remove_strays(nearest(cost, usable), plain, self.clean)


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


@dataclass(frozen=True)
class Blend:
    """Ordered dithering that mixes two colors in quarters. Truer tones, but looks converted."""

    rough: float = 0.1  # penalty for mixing colors that differ much; higher is flatter
    chroma: float = 3.0
    pattern: tuple[tuple[int, int], tuple[int, int]] = ((0, 2), (3, 1))  # order of filling 2x2

    def __call__(self, image: np.ndarray, palette: np.ndarray, limits: Limits) -> np.ndarray:
        a, b = _PAIRS.T
        weight = np.array([1, self.chroma, self.chroma])
        share = np.arange(5) / 4
        light = to_light(palette)
        mixes = light_to_oklab(
            light[a][:, None] * (1 - share)[:, None] + light[b][:, None] * share[:, None]
        )
        contrast = ((palette[a] - palette[b]) ** 2 * weight).sum(-1)
        penalty = self.rough * contrast[:, None] * share * (1 - share)
        cost = np.empty((HEIGHT, WIDTH, len(_PAIRS)))
        parts = np.empty(cost.shape, int)
        for y, line in enumerate(image):  # by line, to save memory
            c = ((line[:, None, None] - mixes) ** 2 * weight).sum(-1) + penalty
            parts[y], cost[y] = c.argmin(-1), c.min(-1)
        cost[~(limits.allowed[..., a] & limits.allowed[..., b])] = 1e3

        cells = _cells(cost)
        index = {(int(p), int(q)): i for i, (p, q) in enumerate(_PAIRS)}
        pairs_of = [[index[int(p), int(q)] for p, q in combinations(s, 2)] for s in _SETS]
        usable = limits.colors(np.stack([cells[:, :, i].min(-1).sum(1) for i in pairs_of], 1))
        cost[~(usable[..., a] & usable[..., b])] = np.inf
        best = cost.argmin(-1)
        order = np.tile((np.array(self.pattern) + 0.5) / 4, (HEIGHT // 2, WIDTH // 2))
        part = np.take_along_axis(parts, best[..., None], -1)[..., 0] / 4
        mixed = np.where(part > order, b[best], a[best])
        # Where `avoid` leaves no pair, use the best single color.
        single = nearest(distance(image, palette, self.chroma), usable)
        return np.where(np.isfinite(cost.min(-1)), mixed, single)


CHECKER = Seams()
COMB = Seams(row=0.7, teeth=2.5)


# --- Picture ---------------------------------------------------------------------------------


class ColorClash(ValueError):
    """Pixels that the hardware cannot show. `cells`: (column, row) of the 4x8 cells."""

    def __init__(self, message: str, cells: list[tuple[int, int]]) -> None:
        super().__init__(message)
        self.cells = cells


@dataclass(frozen=True)
class Picture:
    """A multicolor bitmap as the VIC-II reads it. Make one with `convert` or `encode`."""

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


def encode(pixels: np.ndarray, background: int | None = None) -> Picture:
    """Make a `Picture` from 200x160 color numbers, such as hand-edited `Picture.pixels`.

    Raises `ColorClash` if a cell has more than 3 colors besides the background."""
    pixels = np.asarray(pixels)
    if pixels.shape != (HEIGHT, WIDTH) or not np.issubdtype(pixels.dtype, np.integer):
        raise ValueError(f"Expected 200x160 integers, got {pixels.shape} {pixels.dtype}")
    if pixels.min() < 0 or pixels.max() > 15:
        raise ValueError("Colors must be 0..15")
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


def convert(
    image: np.ndarray,
    method: Method | Callable[[np.ndarray, np.ndarray, Limits], np.ndarray] = CHECKER,
    *,
    background: int | None = None,
    avoid: Iterable[tuple[Box, Iterable[int]]] = (),
    palette: np.ndarray = PALETTE,
) -> Picture:
    """Convert a 200x160x3 Oklab image, from `load` and usually `tone`, with any `Method`.

    `avoid`: colors that must not appear in a part, such as [((60, 40, 90, 90), {11, 12, 15})].
    """
    if image.shape != (HEIGHT, WIDTH, 3):
        raise ValueError(f"Expected a 200x160x3 image, got {image.shape}")
    if background is not None and background not in range(16):
        raise ValueError(f"Background {background} is not 0..15")
    allowed = np.ones((HEIGHT, WIDTH, 16), bool)
    for (x0, y0, x1, y1), colors in avoid:
        allowed[y0:y1, x0:x1, list(colors)] = False
    if not allowed.any(-1).all():
        raise ValueError("`avoid` leaves pixels without any color")
    pixels = np.asarray(method(image, to_oklab(palette), Limits(allowed, background)))
    picture = encode(pixels, background)
    bad = ~np.take_along_axis(allowed, pixels[..., None], -1)[..., 0]
    if bad.any():
        y, x = np.argwhere(bad)[0]
        raise ValueError(f"{bad.sum()} pixels have a color from `avoid`, first at ({x}, {y})")
    return picture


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
