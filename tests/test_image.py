"""Needs numpy and Pillow: uv run --all-extras pytest"""

import shutil
import subprocess
from dataclasses import replace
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


@pytest.mark.parametrize("method", [vi.CHECKER, vi.COMB, vi.Blend()])
def test_methods_obey_the_hardware(ball: np.ndarray, method: vi.Method) -> None:
    p = vi.convert(ball, method)
    assert (len(p.bitmap), len(p.screen), len(p.colors)) == (8000, 1000, 1000)
    assert colors_per_cell(p.pixels) <= 4
    assert len(np.unique(p.pixels)) > 4
    assert p == vi.convert(ball, method)  # repeatable


def test_seams_leave_shades_flat(ball: np.ndarray) -> None:
    assert sparse_dots(vi.convert(ball, vi.Blend()).pixels) > 0.01  # the measure can fail
    for method in (vi.CHECKER, vi.COMB):
        assert sparse_dots(vi.convert(ball, method).pixels) < 0.001


def test_parameters_change_the_seams(ball: np.ndarray) -> None:
    def single(row: float) -> float:
        """Share of the seam pixels that differ from both side neighbors: no teeth."""
        p = vi.convert(ball, replace(vi.COMB, row=row)).pixels
        own, up, down = p[1:-1, 1:-1], p[:-2, 1:-1], p[2:, 1:-1]
        seam = (up == down) & (up != own)
        alone = (own != p[1:-1, :-2]) & (own != p[1:-1, 2:])
        return float((seam & alone).sum() / seam.sum())

    assert single(0.0) > 2 * single(1.0)


def test_custom_method(ball: np.ndarray) -> None:
    def flat(image: np.ndarray, palette: np.ndarray, limits: vi.Limits) -> np.ndarray:
        cost = vi.distance(image, palette)
        return vi.nearest(cost, limits.fit(cost))

    assert colors_per_cell(vi.convert(ball, flat).pixels) <= 4

    def illegal(image: np.ndarray, palette: np.ndarray, limits: vi.Limits) -> np.ndarray:
        return np.indices((200, 160)).sum(0) % 16  # diagonal stripes

    with pytest.raises(vi.ColorClash, match="1000 cells"):
        vi.convert(ball, illegal)


@pytest.mark.parametrize("method", [vi.CHECKER, vi.Blend()])
def test_background_and_avoid(ball: np.ndarray, method: vi.Method) -> None:
    box, grays = (50, 40, 110, 160), {11, 12, 15}
    p = vi.convert(ball, method, background=6, avoid=[(box, grays)])
    assert p.background == 6
    assert not np.isin(p.pixels[40:160, 50:110], list(grays)).any()
    with pytest.raises(ValueError, match="without any color"):
        vi.convert(ball, method, avoid=[(box, range(16))])
    with pytest.raises(ValueError, match="from `avoid`"):
        vi.convert(ball, lambda *_: np.zeros((200, 160), int), avoid=[(box, {0})])


def test_encode_edited_pixels(ball: np.ndarray) -> None:
    p = vi.convert(ball)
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

    p = vi.convert(vi.tone(top))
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
    assert np.isfinite(vi.tone(np.zeros((200, 160, 3)))).all()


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
    p = vi.convert(ball, vi.COMB)
    p.save(tmp_path / "p.prg")
    p.save(tmp_path / "p.koa")
    programs = [tmp_path / "p.prg"]
    if shutil.which("cl65"):  # the viewer in references/images.md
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
