"""Contributed tool to draw C64 pixel art with Nano Banana. Not part of the peek6510 library.

The model gets finished C64 pixel art as style references and a checkerboard with one cell per C64
pixel to paint on. `read` then takes the pixels from the drawing one by one: nothing is scaled or
dithered here.

Each picture costs money. `NanoBanana` logs the cost and stops at a budget.
Guide: references/image-nano-banana.md.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import time
import urllib.error
import urllib.request
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# First, because it installs numpy in a pysess session.
from peek6510.image import HEIGHT, WIDTH, Picture, fit, to_oklab

# isort: split
import numpy as np
from PIL import Image

MODEL = "gemini-nano-banana-3"
URL = "https://generativelanguage.googleapis.com/v1beta/"
PRICES = 1.50, 7.50, 30.00  # dollars per million tokens: input, thinking, image (2026-12)
SIZE = "2K"  # at 1K, half of the drawings had square pixels
IMAGE_TOKENS = 1680  # of a 2K image
GUESS = 0.075  # dollars for one picture, a bit too high; a batch costs half

# The colors named in the prompt. The references are changed to the same ones.
PAINTS = {
    "black": "000000",
    "white": "FFFFFF",
    "red": "753D3D",
    "cyan": "7BB4B4",
    "purple": "7D4488",
    "green": "5C985C",
    "blue": "343383",
    "yellow": "CBCC7C",
    "orange": "7C552F",
    "brown": "523E00",
    "light red": "A76F6F",
    "dark gray": "4E4E4E",
    "gray": "767676",
    "light green": "9FDB9F",
    "light blue": "6D6CBC",
    "light gray": "A3A3A3",
}
RGB = np.array([list(bytes.fromhex(h)) for h in PAINTS.values()], np.uint8)
CELL_X, CELL_Y = 16, 8  # size of one C64 pixel in the drawing, 2560x1600

RULES = (
    "Commodore 64 multicolor pixel art of the quality that wins demoscene competitions, landscape "
    "format.\n"
    "Images 1 to {count}: style reference. Finished C64 artworks by master pixel artists, enlarged "
    "so that every pixel is visible. Take only the technique from them: brick shaped pixels, "
    "palette, contrast, how shades step from hue to hue, where dithering is placed. Their "
    "subjects, faces, letters and compositions must not appear in the new picture.\n"
    "Last image: the canvas to paint on. Each checker cell is exactly one pixel of the new "
    "picture, a brick twice as wide as it is tall. Fill every cell with one flat color, keep the "
    "cell edges exactly where they are, and cover the whole canvas so that no checker pattern of "
    "the empty canvas remains.\n"
    "Every pixel is one flat, hard edged brick on one regular grid: no blur, no smooth gradients, "
    "no detail finer than a brick. Only these 16 colors: "
    + ", ".join(f"{name} #{code}" for name, code in PAINTS.items())
    + ". Any small area uses at most 4 of them, so neighboring details share colors.\n"
)


def scene(what: str) -> str:
    """Prompt for a full-screen picture. `what`: subject, light, colors and background."""
    return (
        "How a demoscene artist draws: large solid black areas, one big subject with strong light, "
        "crisp flat shapes with hard edges. Shading goes in small steps of brightness through "
        "unexpected hues (for example brown, red, light red, yellow, white, or blue, purple, light "
        "blue, cyan, white). Dithering is sparse and hand placed: an even checkerboard or "
        "alternating rows only in a narrow band where two neighboring shades meet, never a texture "
        "over the whole picture. Bright areas stay clean.\n"
        f"Draw a new original picture: {what} No text, no border, full frame."
    )


def logo(word: str, look: str) -> str:
    """Prompt for a logo. `look`: shape of the letters, material and colors."""
    return (
        f'Draw a new original demo group logo with the word "{word}", all letters readable and '
        f"spelled {' '.join(word)}. {look} Solid black background. No other text, no border. The "
        "logo fills the width."
    )


def canvas() -> Image.Image:
    """The checkerboard to paint on, one cell per C64 pixel."""
    dark = np.indices((HEIGHT, WIDTH)).sum(0) % 2 == 0
    gray = np.where(dark, 0x4E, 0x76).astype(np.uint8)
    return Image.fromarray(gray.repeat(CELL_Y, 0).repeat(CELL_X, 1)).convert("RGB")


def reference(path: str | Path) -> Image.Image:
    """C64 pixel art without border, in the colors of the prompt, enlarged with hard pixels."""
    with Image.open(path) as im:
        rgb = im.convert("RGB")
    if rgb.size == (384, 272):  # VICE screenshot with border
        rgb = rgb.crop((32, 35, 352, 235))
    if rgb.size not in ((160, 200), (320, 200)):
        raise ValueError(
            f"{path} is {rgb.width}x{rgb.height}: a reference is C64 pixel art at its original "
            "size, 160x200, 320x200, or 384x272 with border"
        )
    wide = np.asarray(rgb)[:, :: rgb.width // WIDTH]  # hires details would teach narrow pixels
    colors = Image.fromarray(RGB[_nearest(wide)])
    return colors.resize((WIDTH * CELL_X, HEIGHT * CELL_Y), Image.Resampling.NEAREST)


def pixel_size(drawing: Image.Image) -> tuple[float, float]:
    """Width and height of a drawn pixel, from the rhythm of the edges."""
    a = np.asarray(drawing.convert("RGB")).astype(float)

    def waves(axis: int, sizes: np.ndarray) -> np.ndarray:
        edges = np.abs(np.diff(a, axis=axis)).sum(2).mean(1 - axis)
        place = np.arange(1, len(edges) + 1)
        return np.abs(np.exp(-2j * np.pi * place / sizes[:, None]) @ (edges - edges.mean()))

    scale = np.linspace(0.8, 1.3, 501)
    wide, high = scale * a.shape[1] / WIDTH, scale * a.shape[0] / HEIGHT
    full, half = waves(1, wide), waves(1, wide / 2)
    # Pixels of half the width have edges in the middle of a cell, which cancel the full wave.
    width = wide[full.argmax()] if full.max() > half.max() / 2 else wide[half.argmax()] / 2
    return float(width), float(high[waves(0, high).argmax()])


def read(path: str | Path) -> Picture:
    """The C64 pixels of a drawing. Where a cell has too many colors, the nearest ones are used.

    A drawing with fewer pixels than 160x200 gets black bars. Warns when the pixels are not twice
    as wide as high: such a picture loses details, so check it by eye.
    """
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"))
        wide, high = pixel_size(im)
    if not 1.9 < wide / high < 2.1:
        text = f"{path}: pixels are {wide:.1f}x{high:.1f}, not twice as wide as high"
        warnings.warn(text, stacklevel=2)
    if 0.9 < wide / high < 1.1:  # hires: one of two pixels is used
        wide *= 2
    height, width = rgb.shape[:2]
    columns, rows = round(width / wide), round(height / high)
    if not 1.9 < wide / high < 2.1:
        columns, rows = WIDTH, HEIGHT
    columns, rows = min(columns, WIDTH), min(rows, HEIGHT)

    def samples(count: int, size: int, inside: Sequence[float]) -> np.ndarray:
        return ((np.arange(count)[:, None] + inside) * size / count).astype(int).ravel()

    # All samples in the right half: two narrow pixels must not be mixed.
    y, x = samples(rows, height, (0.4, 0.6)), samples(columns, width, (0.6, 0.7, 0.8))
    cells = rgb[y][:, x].reshape(rows, 2, columns, 3, 3)
    pixels = np.zeros((HEIGHT, WIDTH), int)
    top, left = (HEIGHT - rows) // 2, (WIDTH - columns) // 2
    pixels[top : top + rows, left : left + columns] = _nearest(np.median(cells, axis=(1, 3)))
    return fit(pixels)


class NanoBanana:
    """Draws into `folder`: `<name>.png` as it came, `<name>.txt` with the prompt, `costs.csv`.

    A name that is already drawn is read from the folder and costs nothing. `budget` is the limit
    in dollars for everything in the folder. The key is `key` or `$GEMINI_API_KEY`.
    """

    def __init__(self, folder: str | Path, budget: float = 1.0, key: str | None = None) -> None:
        self.folder, self.budget = Path(folder), budget
        self.key = key or os.environ.get("GEMINI_API_KEY", "")
        self.folder.mkdir(parents=True, exist_ok=True)

    def draw(self, name: str, prompt: str, references: Sequence[str | Path]) -> Picture:
        """One picture now, in about 20 seconds."""
        if not self._drawn(name, prompt):
            self._check_budget(GUESS)
            answer = self._call(f"models/{MODEL}:generateContent", _request(prompt, references))
            self._keep(name, answer, batch=False)
            self._path(name, ".txt").write_text(prompt)
        return read(self._path(name, ".png"))

    def submit(self, prompts: Mapping[str, str], references: Sequence[str | Path]) -> str:
        """Order pictures at half price: minutes, at worst a day. Returns the id for `collect`."""
        missing = {n: p for n, p in prompts.items() if not self._drawn(n, p)}
        if not missing:
            raise ValueError("All of these are drawn already")
        self._check_budget(GUESS / 2 * len(missing))
        requests = [
            {"request": _request(p, references), "metadata": {"key": n}} for n, p in missing.items()
        ]
        batch = {"displayName": "c64", "inputConfig": {"requests": {"requests": requests}}}
        answer = self._call(f"models/{MODEL}:batchGenerateContent", {"batch": batch})
        for name, prompt in missing.items():
            self._path(name, ".txt").write_text(prompt)
        return answer["name"]

    def collect(self, batch: str, wait: float = 60) -> dict[str, Picture] | None:
        """The pictures of a batch, or None if it is not ready after `wait` seconds. Ask again."""
        end = time.monotonic() + wait
        while not (answer := self._call(batch)).get("done"):
            if time.monotonic() > end:
                return None
            time.sleep(min(10, max(0, end - time.monotonic())))
        if "response" not in answer:  # canceled, expired or failed
            raise RuntimeError(f"{batch}: {answer.get('error') or answer.get('metadata')}")
        pictures = {}
        for item in answer["response"]["inlinedResponses"]["inlinedResponses"]:
            name = item["metadata"]["key"]
            try:
                if not self._path(name, ".png").exists():
                    self._keep(name, item.get("response") or item, batch=True)
                pictures[name] = read(self._path(name, ".png"))
            except RuntimeError as error:  # keep the other pictures
                warnings.warn(str(error), stacklevel=2)
                self._path(name, ".txt").unlink(missing_ok=True)
        return pictures

    def cancel(self, batch: str) -> None:
        """Stop a batch. Pictures that are not drawn yet are not made."""
        self._call(f"{batch}:cancel", {})

    def spent(self) -> float:
        """Dollars so far, by the token counts of Gemini. The bill of Google is what counts."""
        costs = self.folder / "costs.csv"
        if not costs.exists():
            return 0.0
        with costs.open(newline="") as f:
            return sum(float(row["dollars"]) for row in csv.DictReader(f))

    def _path(self, name: str, suffix: str) -> Path:
        if not name or Path(name).name != name:
            raise ValueError(f"{name!r} is not a file name")
        return self.folder / (name + suffix)

    def _drawn(self, name: str, prompt: str) -> bool:
        text = self._path(name, ".txt")
        if not self._path(name, ".png").exists():
            return False
        if not text.exists() or text.read_text() != prompt:
            raise ValueError(f"{name!r} is already drawn with another prompt: use a new name")
        return True

    def _check_budget(self, cost: float) -> None:
        ordered = [p for p in self.folder.glob("*.txt") if not p.with_suffix(".png").exists()]
        used = self.spent() + GUESS / 2 * len(ordered)
        if used + cost > self.budget:
            raise RuntimeError(
                f"Budget: ${used:.2f} used, ${cost:.2f} more needed, limit ${self.budget:.2f}"
            )

    def _keep(self, name: str, answer: dict[str, Any], batch: bool) -> None:
        """Log the cost first: a drawing that is refused can cost money, too."""
        if usage := answer.get("usageMetadata"):
            self._log(name, usage, batch)
        parts = [
            part
            for candidate in answer.get("candidates", [])
            for part in candidate.get("content", {}).get("parts", [])
            if "inlineData" in part and not part.get("thought")
        ]
        if not parts:
            raise RuntimeError(f"{name!r}: no picture came back: {json.dumps(answer)[:400]}")
        with Image.open(io.BytesIO(base64.b64decode(parts[-1]["inlineData"]["data"]))) as im:
            im.convert("RGB").save(self._path(name, ".png"))

    def _log(self, name: str, usage: dict[str, Any], batch: bool) -> None:
        given = usage.get("promptTokenCount", 0)
        image = sum(
            d.get("tokenCount", 0)
            for d in usage.get("candidatesTokensDetails", [])
            if d.get("modality") == "IMAGE"
        ) or min(IMAGE_TOKENS, usage.get("candidatesTokenCount", 0))
        thinking = max(0, usage.get("totalTokenCount", 0) - given - image)
        tokens = given, thinking, image
        dollars = sum(n * p for n, p in zip(tokens, PRICES, strict=True)) / 1e6
        dollars *= 0.5 if batch else 1.0
        costs = self.folder / "costs.csv"
        new = not costs.exists()
        with costs.open("a", newline="") as f:
            out = csv.writer(f)
            if new:
                out.writerow(["time", "name", "batch", "input", "thinking", "image", "dollars"])
            now = time.strftime("%Y-%m-%d %H:%M")
            out.writerow([now, name, "yes" if batch else "no", *tokens, f"{dollars:.4f}"])

    def _call(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.key:
            raise ValueError("Set GEMINI_API_KEY, or pass key=")
        data = None if body is None else json.dumps(body).encode()
        headers = {"x-goog-api-key": self.key, "Content-Type": "application/json"}
        request = urllib.request.Request(URL + path, data, headers)
        try:
            with urllib.request.urlopen(request, timeout=300) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            text = error.read().decode(errors="replace")[:600]
            raise RuntimeError(f"Gemini answered {error.code}: {text}") from None


def _nearest(rgb: np.ndarray) -> np.ndarray:
    """Color numbers of the nearest `PAINTS`."""
    difference = to_oklab(rgb)[..., None, :] - to_oklab(RGB)
    return (difference**2).sum(-1).argmin(-1)


def _request(prompt: str, references: Sequence[str | Path]) -> dict[str, Any]:
    if len(references) < 2:
        raise ValueError("Give at least 2 references; 5 work well")
    text = RULES.format(count=len(references)) + prompt
    parts: list[dict[str, Any]] = [{"text": text}]
    for image in [*map(reference, references), canvas()]:
        data = io.BytesIO()
        image.save(data, "PNG")
        code = base64.b64encode(data.getvalue()).decode()
        parts.append({"inlineData": {"mimeType": "image/png", "data": code}})
    return {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"imageSize": SIZE},
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }
