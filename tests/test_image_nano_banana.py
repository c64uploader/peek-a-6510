"""The contributed Nano Banana tool, without network. Needs numpy and Pillow."""

import base64
import io
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

SKILL = Path(__file__).parent.parent / "skills/peek-a-6510"
sys.path.insert(0, str(SKILL / "contrib/images"))

import image_nano_banana  # noqa: E402
from image_nano_banana import NanoBanana, logo, read, reference, scene  # noqa: E402
from peek6510.image import PALETTE, fit  # noqa: E402
from PIL import Image  # noqa: E402

PROMPT = scene("a red house.")


def pixels() -> Any:
    """Random pixels with 4 colors in each cell, so that every edge of the grid is there."""
    choice = np.random.default_rng(6510).integers(0, 4, (200, 160))
    return np.array([0, 6, 14, 1])[choice]


def drawing(size: tuple[int, int] = (2560, 1600), rows: int = 200) -> Any:
    rgb = Image.fromarray(image_nano_banana.RGB[pixels()[:rows]])
    return rgb.resize(size, Image.Resampling.NEAREST)


def answer(image: Any = None) -> dict[str, Any]:
    data = io.BytesIO()
    (image or drawing()).save(data, "PNG")
    part = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data.getvalue())}}
    usage = {
        "promptTokenCount": 7000,
        "totalTokenCount": 9680,
        "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": 1680}],
    }
    return {"candidates": [{"content": {"parts": [part]}}], "usageMetadata": usage}


@pytest.fixture
def references(tmp_path: Path) -> list[Path]:
    path = tmp_path / "scene.png"
    fit(pixels()).save(path)
    return [path] * 5


@pytest.fixture
def painter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Records the calls in `painter.calls` and gives the answers in `painter.answers`."""
    g: Any = NanoBanana(tmp_path / "out", key="test")
    g.calls, g.answers = [], []

    def call(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        g.calls.append((path, body))
        return g.answers.pop(0)

    monkeypatch.setattr(g, "_call", call)
    return g


def test_reads_the_pixels_one_by_one(tmp_path: Path) -> None:
    drawing().save(tmp_path / "d.png")
    assert (read(tmp_path / "d.png").pixels == pixels()).all()


def test_fewer_rows_get_black_bars(tmp_path: Path) -> None:
    drawing((2720, 1530), rows=180).save(tmp_path / "d.png")
    got = read(tmp_path / "d.png").pixels
    assert not got[:10].any() and not got[190:].any()
    assert (got[10:190] == pixels()[:180]).all()


def test_wrong_pixel_shape_warns(tmp_path: Path) -> None:
    drawing(rows=160).save(tmp_path / "d.png")
    with pytest.warns(UserWarning, match=r"pixels are 16\.0x10\.0"):
        read(tmp_path / "d.png")


def test_narrow_pixels_warn_and_are_not_mixed(tmp_path: Path) -> None:
    hires = np.random.default_rng(1).integers(0, 2, (200, 320)) * 6  # black and blue
    rgb = Image.fromarray(image_nano_banana.RGB[hires])
    rgb.resize((2560, 1600), Image.Resampling.NEAREST).save(tmp_path / "d.png")
    with pytest.warns(UserWarning, match=r"pixels are 8\.0x8\.0"):
        got = read(tmp_path / "d.png").pixels
    assert (got == hires[:, 1::2]).all()


def test_reference_gets_the_colors_of_the_prompt(tmp_path: Path) -> None:
    stripes = np.arange(16).repeat(20)[None].repeat(200, 0)
    Image.fromarray(PALETTE[stripes].astype(np.uint8)).save(tmp_path / "r.png")
    got = np.asarray(reference(tmp_path / "r.png"))
    assert got.shape == (1600, 2560, 3)
    assert (got[0, 80::160] == image_nano_banana.RGB).all()


def test_reference_must_be_a_c64_picture(tmp_path: Path) -> None:
    Image.new("RGB", (640, 480)).save(tmp_path / "r.png")
    with pytest.raises(ValueError, match="640x480"):
        reference(tmp_path / "r.png")


def test_draw_logs_the_cost_and_draws_only_once(painter: Any, references: list[Path]) -> None:
    painter.answers = [answer()]
    first = painter.draw("house", PROMPT, references)
    assert (first.pixels == pixels()).all()
    assert painter.spent() == pytest.approx((7000 * 1.5 + 1000 * 7.5 + 1680 * 30) / 1e6, abs=1e-4)
    assert (painter.draw("house", PROMPT, references).pixels == first.pixels).all()
    assert len(painter.calls) == 1
    parts = painter.calls[0][1]["contents"][0]["parts"]
    assert "Images 1 to 5" in parts[0]["text"] and len(parts) == 7
    with pytest.raises(ValueError, match="another prompt"):
        painter.draw("house", logo("PEEK", "Gold."), references)


def test_budget_stops_before_the_call(painter: Any, references: list[Path]) -> None:
    painter.budget = 0.05
    with pytest.raises(RuntimeError, match="Budget"):
        painter.draw("house", PROMPT, references)
    assert not painter.calls


def test_ordered_pictures_count_for_the_budget(painter: Any, references: list[Path]) -> None:
    painter.budget = 0.08
    painter.answers = [{"name": "batches/1"}]
    painter.submit({"a": PROMPT, "b": PROMPT}, references)
    with pytest.raises(RuntimeError, match="Budget"):
        painter.submit({"c": PROMPT}, references)


def test_batch_keeps_the_good_pictures(painter: Any, references: list[Path]) -> None:
    items = [
        {"metadata": {"key": "a"}, "response": answer()},
        {"metadata": {"key": "b"}, "error": {"message": "refused"}},
    ]
    done = {"done": True, "response": {"inlinedResponses": {"inlinedResponses": items}}}
    painter.answers = [{"name": "batches/1"}, {}, done, done]
    batch = painter.submit({"a": PROMPT, "b": PROMPT}, references)
    assert painter.collect(batch, wait=0) is None
    with pytest.warns(UserWarning, match="refused"):
        assert list(painter.collect(batch)) == ["a"]
    half = painter.spent()
    assert half == pytest.approx((7000 * 1.5 + 1000 * 7.5 + 1680 * 30) / 2e6, abs=1e-4)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        painter.collect(batch)
    assert painter.spent() == half


def test_canceled_batch_is_an_error(painter: Any) -> None:
    painter.answers = [{"done": True, "error": {"message": "canceled"}}]
    with pytest.raises(RuntimeError, match="canceled"):
        painter.collect("batches/1")


def test_a_name_stays_in_the_folder(painter: Any, references: list[Path]) -> None:
    with pytest.raises(ValueError, match="not a file name"):
        painter.draw("../house", PROMPT, references)
    assert not painter.calls
