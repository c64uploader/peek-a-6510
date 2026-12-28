"""Needs numpy and Pillow: uv run --all-extras pytest"""

import shutil
import subprocess
from itertools import combinations
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

from peek6510 import image as vi  # noqa: E402
from peek6510.vice import Vice  # noqa: E402
from PIL import Image  # noqa: E402


@pytest.fixture(scope="module")
def ball() -> np.ndarray:
    """A lit ball on black, with colors on both sides."""
    y, x = np.mgrid[-1:1:200j, -1.6:1.6:160j]
    light = np.clip(1 - np.hypot(x + 0.3, y + 0.3), 0, 1) * (np.hypot(x, y) < 0.9)
    return np.stack([light, 0.08 * light * np.sign(x), 0.06 * light], -1)


def colors_per_cell(pixels: np.ndarray) -> int:
    cells = pixels.reshape(25, 8, 40, 4).swapaxes(1, 2).reshape(1000, 32)
    return max(len(set(c)) for c in cells.tolist())


def sparse_dots(pixels: np.ndarray) -> float:
    """Share of 4x4 windows where one pixel of every 2x2 differs from an even rest."""
    v = np.lib.stride_tricks.sliding_window_view(pixels, (4, 4)).reshape(-1, 16)
    row, col = np.indices((4, 4)).reshape(2, -1) % 2
    hit = np.zeros(len(v), bool)
    for phase in range(4):
        dot = (row == phase // 2) & (col == phase % 2)
        a, b = v[:, dot], v[:, ~dot]
        hit |= (a == a[:, :1]).all(1) & (b == b[:, :1]).all(1) & (a[:, 0] != b[:, 0])
    return float(hit.mean())


def classic(source: np.ndarray, **options: float) -> vi.Picture:
    return (vi.tone(saturation=1.0) | vi.checker(**options))(source)


def test_a_look_obeys_the_hardware(ball: np.ndarray) -> None:
    for dither in (vi.checker, vi.checker(row=0.7), vi.ramps("064A71")):
        p = (vi.tone | dither)(ball)
        assert (len(p.bitmap), len(p.screen), len(p.colors)) == (8000, 1000, 1000)
        assert colors_per_cell(p.pixels) <= 4
        assert len(np.unique(p.pixels)) > 4
        assert sparse_dots(p.pixels) < 0.001
        assert p == (vi.tone | dither)(ball)  # repeatable
    dots = np.where(np.indices((200, 160)).max(0) % 2 | np.indices((200, 160)).min(0) % 2, 0, 1)
    assert sparse_dots(dots) > 0.5  # the measure can fail


def test_options_change_the_seams(ball: np.ndarray) -> None:
    def single(row: float) -> float:
        """Share of the seam pixels that differ from both side neighbors: no teeth."""
        p = classic(ball, row=row).pixels
        own, up, down = p[1:-1, 1:-1], p[:-2, 1:-1], p[2:, 1:-1]
        seam = (up == down) & (up != own)
        alone = (own != p[1:-1, :-2]) & (own != p[1:-1, 2:])
        return float((seam & alone).sum() / seam.sum())

    assert single(0.0) > 2 * single(1.0)


def test_search_finds_the_best_colors() -> None:
    """The fast search against trying the sets one by one."""
    cost = np.random.default_rng(1).random((200, 160, 16)).astype(np.float32)
    cells = cost.reshape(25, 8, 40, 4, 16).swapaxes(1, 2).reshape(1000, 32, 16)
    sets = list(combinations(range(16), 4))
    slow = np.stack([cells[:, :, s].min(-1).sum(1) for s in sets], 1)
    best = min(slow[:, [b in s for s in sets]].min(1).sum() for b in range(16))
    usable = vi.cell_colors(cost)
    assert np.where(usable, cost, np.inf).min(-1).sum() == pytest.approx(best, rel=1e-5)
    assert (usable.sum(-1) == 4).all()


def test_steps_return_an_image_a_mask_or_pixels(ball: np.ndarray) -> None:
    @vi.step
    def left(art: vi.Art, columns: int = 40) -> np.ndarray:
        return np.indices((200, 160))[1] < columns

    @vi.step
    def fill(art: vi.Art, color: int = 5) -> np.ndarray:
        return np.where(art.mask, color, art.pixels)

    def dark(art: vi.Art) -> np.ndarray:  # a plain function works too
        return art.image * 0.0

    look = dark | left(columns=8) | vi.checker | fill(3)
    assert repr(look) == "dark | left(columns=8) | checker | fill(3)"
    p = look(ball).pixels
    assert (p[:, :8] == 3).all() and (p[:, 8:] == 0).all()
    more = look | left | fill  # a look can be extended, and stays the same
    assert (more(ball).pixels[:, :40] == 5).all()
    assert len(look.steps) == 4
    assert left.run(ball).mask.sum() == 40 * 200
    assert np.array_equal(ball, ball.copy())


def test_mistakes_are_explained(ball: np.ndarray) -> None:
    @vi.step
    def paint(art: vi.Art) -> np.ndarray:
        return np.where(art.mask, 1, art.pixels)

    with pytest.raises(LookupError, match="No mask yet") as e:
        (vi.checker | paint)(ball)
    assert "in step paint of checker | paint" in e.value.__notes__[0]
    with pytest.raises(LookupError, match="No pixels yet"):
        (vi.tone | vi.tone)(ball)
    with pytest.raises(TypeError, match="got NoneType"):
        ((lambda art: None) | vi.checker)(ball)
    with pytest.raises(TypeError, match="saturatoin"):
        vi.tone(saturatoin=2)
    with pytest.raises(ValueError, match="hex digits"):
        (vi.tone | vi.ramps("06G"))(ball)
    with pytest.raises(ValueError, match="200x160x3"):
        (vi.tone | vi.checker)(ball[:100])


def test_ramps_climb_from_dark_to_light() -> None:
    y = np.tile(np.linspace(0, 1, 200)[:, None], (1, 160))
    warm = np.dstack([y, 0 * y + 0.05, 0 * y])
    pixels = vi.Look(vi.ramps("064A71", "0", spread=0))(warm).pixels
    seen = [int(np.bincount(row).argmax()) for row in pixels]
    assert list(dict.fromkeys(seen)) == [0, 6, 4, 10, 7, 1]
    blue = warm * [1, 0, 0] - [0, 0, 0.1]
    assert not vi.Look(vi.ramps("064A71", "0"))(blue).pixels.any()


def test_fit_replaces_what_does_not_fit() -> None:
    y, x = np.indices((200, 160))
    crowded = np.where(y < 8, (x + y) % 16, 6)
    p = vi.fit(crowded).pixels
    assert colors_per_cell(p) <= 4
    assert (p[8:] == 6).all()
    with pytest.raises(vi.ColorClash):
        vi.encode(crowded)


def test_encode_edited_pixels(ball: np.ndarray) -> None:
    p = classic(ball)
    pixels = p.pixels
    assert np.array_equal(vi.encode(pixels).pixels, pixels)
    pixels[16:24, 40:44] = np.arange(32).reshape(8, 4) % 5
    with pytest.raises(vi.ColorClash) as e:
        vi.encode(pixels, background=0 if p.background != 0 else 9)
    assert (10, 2) in e.value.cells


def test_load_tone_and_save(tmp_path: Path) -> None:
    source = Image.new("RGBA", (400, 800), (255, 255, 255, 255))
    source.paste((200, 40, 40, 255), (0, 0, 400, 300))
    source.paste((0, 0, 0, 0), (0, 0, 400, 40))  # transparent counts as black
    source.save(tmp_path / "in.png")
    top = vi.load(tmp_path / "in.png", focus=(0.5, 0))
    assert top.shape == (200, 160, 3)
    assert top[0, 0, 0] < 0.01 < top[100, 80, 1]  # black, then red
    assert abs(vi.load(tmp_path / "in.png", focus=(0.5, 1))[100, 80, 0] - 1) < 0.01  # white

    p = (vi.tone | vi.checker)(top)
    for suffix, size in ((".koa", 10003), (".prg", 0x2000 - 0x0801 + 10003)):
        p.save(tmp_path / f"p{suffix}")
        assert (tmp_path / f"p{suffix}").stat().st_size == size
    p.save(tmp_path / "p.png")
    assert Image.open(tmp_path / "p.png").size == (320, 200)
    vi.sheet({"a": p, "b": p}, tmp_path / "sheet.png")
    assert Image.open(tmp_path / "sheet.png").width == 2 * 648
    with pytest.raises(ValueError, match="suffix"):
        p.save(tmp_path / "p.gif")


def test_tone_survives_a_flat_image() -> None:
    assert np.isfinite(vi.tone.run(np.zeros((200, 160, 3))).image).all()


VIEWER = """
        .segment "CODE"
start:  sei
        ldx #0
copy:   .repeat 4, i
        lda pic+8000+i*256,x
        sta $0400+i*256,x
        lda pic+9000+i*256,x
        sta $d800+i*256,x
        .endrepeat
        inx
        bne copy
        lda pic+10000
        sta $d021
        lda #$18
        sta $d018
        lda #$d8
        sta $d016
        lda #$3b
        sta $d011
done:   jmp done
        .res $2000-$080d-(*-start)
pic:    .incbin "p.koa", 2
"""


@pytest.mark.skipif(not shutil.which("x64sc"), reason="x64sc not found on PATH")
def test_same_pixels_in_vice(tmp_path: Path, ball: np.ndarray) -> None:
    p = classic(ball, row=0.7)
    p.save(tmp_path / "p.prg")
    p.save(tmp_path / "p.koa")
    programs = [tmp_path / "p.prg"]
    if shutil.which("cl65"):  # the viewer in references/image.md
        (tmp_path / "v.s").write_text(VIEWER)
        cmd = ["cl65", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__", "-o", "v.prg"]
        subprocess.run([*cmd, "v.s"], cwd=tmp_path, check=True)
        programs.append(tmp_path / "v.prg")
    v = Vice.launch()
    try:
        for program in programs:
            v.autostart(program)
            for _ in range(40):  # loading takes seconds; both viewers turn on bitmap mode last
                v.run(0.25)
                if v.u8(0xD011) & 0x20:
                    break
            v.step_frames(2)
            assert p.diff(v.frame("inner")) == 0, program.name
        v.poke(0x2000 + 100 * 8, bytes(b ^ 0xFF for b in p.bitmap[800:808]))
        v.step_frames(2)
        assert p.diff(v.frame("inner")) > 0  # the comparison can fail
    finally:
        v.quit()
