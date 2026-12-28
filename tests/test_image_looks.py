"""The contributed looks and the guide. Needs numpy and Pillow: uv run --all-extras pytest"""

import re
import sys
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

SKILL = Path(__file__).parent.parent / "skills/peek-a-6510"
sys.path.insert(0, str(SKILL / "contrib/images"))

import image_looks  # noqa: E402
from peek6510 import image  # noqa: E402
from PIL import Image  # noqa: E402

GUIDE = SKILL / "references/image.md"
Y, X = np.indices((200, 160))
BALL = np.hypot(2 * (X - 100), Y - 120) < 60
LOOKS = {k: v for k, v in vars(image_looks).items() if isinstance(v, image.Look) and k != "poster"}


@pytest.fixture(scope="module")
def ball() -> np.ndarray:
    """A lit orange ball on a dark, plain background, with a speck beside it."""
    light = np.where(BALL, 0.4 + 0.5 * np.clip((160 - Y) / 100, 0, 1), 0.05)
    light[30:36, 20:24] = 0.9
    return np.dstack([light, 0.06 * BALL, 0.08 * BALL])


def test_every_look_makes_a_different_picture(ball: np.ndarray) -> None:
    pictures = {name: look(ball) for name, look in LOOKS.items()}
    assert {"classic", "neon"} < set(pictures)
    assert len({p.bitmap + p.screen + p.colors for p in pictures.values()}) == len(pictures)


def test_backdrop_is_found_without_specks(ball: np.ndarray) -> None:
    mask = image_looks.backdrop.run(ball).mask
    assert (mask != BALL).mean() > 0.97
    assert mask[33, 22]
    assert not image_looks.backdrop(islands=0).run(ball).mask[33, 22]
    noise = np.random.default_rng(1).random((200, 160, 3)) * [1, 0.1, 0.1]
    assert not image_looks.backdrop.run(noise).mask.any()


def test_parts_are_numbered_by_connection() -> None:
    mask = np.zeros((200, 160), bool)
    mask[10:190, 10] = mask[189, 10:150] = mask[10:190, 149] = True  # a U
    mask[50:60, 50:60] = True
    parts = image_looks._parts(mask)
    assert parts[10, 10] == parts[10, 149] != parts[55, 55]
    assert np.array_equal(parts >= 0, mask)
    assert len(np.unique(parts)) == 3


def test_sunset_and_outline_paint_only_the_mask(ball: np.ndarray) -> None:
    before = image_looks.poster | image.ramps("064A71")
    art = before.run(ball)
    after = (before | image_looks.sunset("5D", sun="3")).run(ball).pixels
    assert np.array_equal(after[~art.mask], art.pixels[~art.mask])
    assert set(np.unique(after[art.mask])) == {3, 5, 13}
    line = (before | image_looks.outline(2, width=2)).run(ball).pixels
    assert np.array_equal(line[~art.mask], art.pixels[~art.mask])
    assert 0 < (line == 2).sum() < 0.1 * line.size


def test_sun_is_partly_behind_the_subject() -> None:
    cx, cy, radius = image_looks._sun_place(~BALL)
    seen = (~BALL)[np.hypot(2 * (X - cx), Y - cy) < radius].mean()
    assert 0.4 < seen < 0.9


def test_relight_ignores_the_mask(ball: np.ndarray) -> None:
    bright = np.where(BALL[..., None], ball, [0.97, 0, 0])

    def background(art: image.Art) -> np.ndarray:
        return ~BALL

    masked = (background | image_looks.relight).run(bright).image[..., 0][BALL]
    assert masked.max() == 1
    assert np.ptp(masked) > np.ptp(image_looks.relight.run(bright).image[..., 0][BALL])
    assert np.isfinite(image_looks.relight.run(np.zeros((200, 160, 3))).image).all()


def test_guide_examples_run(tmp_path: Path, ball: np.ndarray) -> None:
    image_looks.classic(ball).image(2).save(tmp_path / "face.png")
    text = GUIDE.read_text().split("## 2.")[1].split("## 4.")[0].replace("/tmp/", f"{tmp_path}/")
    names: dict[str, Any] = {}
    for code in re.findall(r"```python\n(.*?)```", text, re.S):
        exec(code, names)
    assert Image.open(tmp_path / "mine.png").size == (320, 200)
    assert (names["mine"](ball).pixels[:4] == 6).all()
