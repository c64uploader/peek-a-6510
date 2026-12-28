"""The contributed drawing tools. Needs numpy and Pillow: uv run --all-extras pytest"""

import re
import sys
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

SKILL = Path(__file__).parent.parent / "skills/peek-a-6510"
sys.path.insert(0, str(SKILL / "contrib/images"))

import image_redraw  # noqa: E402
from PIL import Image  # noqa: E402

BOX = [(400, 200), (600, 200), (600, 500), (400, 500)]


@pytest.fixture(scope="module")
def photo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An evening sky over dark ground, with a green wall and a few bare trunks."""
    y, x = np.mgrid[:1325, :2048]
    rgb = np.dstack([60 + y / 12, 60 + y / 12, 80 + y / 12])
    rgb[(y > 660) | ((x % 97 < 12) & (x < 380))] = (12, 10, 10)
    rgb[(y >= 200) & (y < 500) & (x >= 400) & (x < 600)] = (70, 150, 70)
    path = tmp_path_factory.mktemp("photo") / "photo.png"
    Image.fromarray(rgb.astype(np.uint8)).save(path)
    return path


@pytest.fixture(scope="module")
def view(photo: Path) -> image_redraw.View:
    return image_redraw.View(photo, x=0, y=0, width=1600)


def plain(color: int) -> Any:
    return lambda art: np.full((200, 160), color)


def test_shapes_have_hard_edges_at_the_right_place(view: image_redraw.View) -> None:
    mask = view.inside(BOX)  # 0.1 pixels per photo pixel, 0.2 rows
    assert mask[40:100, 40:60].all()
    assert mask.sum() == 60 * 20
    assert view.at(400, 200) == (40, 40)
    with pytest.raises(ValueError, match="outside the photo"):
        image_redraw.View(view.photo, x=1000, y=0, width=1600)


def test_draw_puts_a_line_around_the_shapes(view: image_redraw.View) -> None:
    p = (plain(6) | image_redraw.draw(view, [("5", BOX)]))(view.image).pixels
    assert (p[40:100, 40:60] == 5).all()
    assert (p[40:100, [39, 60]] == 0).all()
    assert (p[40:100, [38, 61]] == 6).all()


def test_a_faded_shape_ends_in_the_photo(view: image_redraw.View) -> None:
    p = (plain(6) | image_redraw.draw(view, [("5", BOX)], fade=(300, 500)))(view.image).pixels
    assert (p[40:60, 42:58] == 5).all()
    assert (p[95:100, 42:58] == 6).all()


def test_stamps_follow_the_crop(photo: Path) -> None:
    for x in (0, 100):
        view = image_redraw.View(photo, x=x, y=0, width=1600)
        p = (plain(6) | image_redraw.stamp(view, (500, 300, "1.2 .3."), (0, 0, "77")))(view.image)
        left = 50 - x // 10
        assert p.pixels[60:62, left : left + 3].tolist() == [[1, 6, 2], [6, 3, 6]]


def test_suggest_finds_the_color(view: image_redraw.View) -> None:
    assert image_redraw.suggest(view, BOX)[0] in "5D"
    with pytest.raises(ValueError, match="outside the view"):
        image_redraw.suggest(view, [(1900, 0), (1950, 0), (1950, 50)])


def test_glow_fades_into_the_ground_and_keeps_trunks(view: image_redraw.View) -> None:
    sky = image_redraw.glow(view, [(0, 660), (1600, 660)], clear=(700, 1500), sun=(1100, 300, 40))
    before, after = view.image[..., 0], sky.run(view.image).image[..., 0]
    assert np.array_equal(before[140:], after[140:])
    assert after[30, 110] > 0.8  # in the sun
    assert after[30, 80] < after[120, 80]  # brighter toward the horizon
    assert after[20:80, 10].max() < 0.05  # a trunk


def test_guide_examples_run(photo: Path, tmp_path: Path) -> None:
    text = (SKILL / "references/image-redraw.md").read_text().replace("/tmp/photo.jpg", str(photo))
    names: dict[str, Any] = {}
    for code in re.findall(r"```python\n(.*?)```", text.replace("/tmp/", f"{tmp_path}/"), re.S):
        exec(re.sub(r"pysess\.import_file.*\n", "", code), names)
    assert (tmp_path / "moon.prg").exists()
    assert Image.open(tmp_path / "preview.png").width > 300
    assert (tmp_path / "moods.png").exists()
    pictures, view = names["pictures"], names["view"]
    assert len({p.bitmap for p in pictures.values()}) == 4
    again = names["base"] | names["moods"]["moon"] | names["subject"]
    assert again(view.image) == pictures["moon"]  # the same input always gives the same picture
