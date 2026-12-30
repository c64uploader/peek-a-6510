"""The page of a tune for BotDepot, in contrib/."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "contrib" / "botdepot"))
tune_page = pytest.importorskip("tune_page")

WALTZ = ROOT / "skills/peek-a-6510/examples/tunes/slow-waltz.tune"


def data_of(page: str) -> dict:
    found = re.search(r'(?ms)^<script id="data" type="application/json">(.*?)</script>$', page)
    assert found
    return json.loads(found[1])


def test_fill_leaves_the_rest_of_the_template() -> None:
    page = tune_page.fill({"name": "A </script> & B"}, {"audio0": b"one", "audio0-1": b"two"})
    assert data_of(page) == {"name": "A </script> & B"}
    assert "<title>A &lt;/script&gt; &amp; B</title>" in page
    assert re.findall(r'(?m)^<script id="(audio.*?)"', page) == ["audio0", "audio0-1"]
    rest = "END OF WHAT YOU FILL IN. Everything"
    assert page.split(rest)[1] == tune_page.TEMPLATE.read_text().split(rest)[1]


def test_instructions_of_the_template_work(monkeypatch: pytest.MonkeyPatch) -> None:
    text = tune_page.TEMPLATE.read_text()
    found = re.search(r"(?s)( {4}import base64, html.*?)\n\n", text)
    assert found
    code = "\n".join(line[4:] for line in found[1].splitlines())
    monkeypatch.chdir(tune_page.TEMPLATE.parent)
    names: dict = {"NAME": "X", "DATA": {"name": "X"}, "MP3S": {"audio0": b"one"}}
    exec(code, names)
    page = names["page"].replace('{"name": "X"}', '{"name":"X"}')
    assert page == tune_page.fill({"name": "X"}, {"audio0": b"one"})


def test_events_are_the_notes_that_sound() -> None:
    waltz = tune_page.Source(WALTZ, 20)
    notes = tune_page.tune.load(WALTZ)
    for voice in range(3):
        events = waltz.events(voice)
        assert events
        assert all(a[0] + a[1] <= b[0] + 1e-3 for a, b in zip(events, events[1:], strict=False))
        first = next(n for n in notes.notes if n.voice == voice)
        start = notes.at(first.row) * notes.tick / waltz.clock
        assert events[0][0] == pytest.approx(start, abs=0.05)


@pytest.mark.parametrize("late", [0, 7])
def test_align_two_versions(late: int) -> None:
    a, b = tune_page.Source(WALTZ, 20), tune_page.Source(WALTZ, 20)
    a.log = [(cycle + late * a.tick, reg, value) for cycle, reg, value in a.log]
    tune_page.align(a, b)
    n = 500
    assert (a.states()[:n] == b.states()[:n]).all()


def test_bars_move_with_the_sound() -> None:
    a, b = tune_page.Source(WALTZ, 20), tune_page.Source(WALTZ, 20)
    b.log = [(cycle + 100 * b.tick, reg, value) for cycle, reg, value in b.log]
    late = 100 * b.tick / b.clock
    b.bars = [bar + late for bar in b.bars]
    b.labels = [(start + late, length, name) for start, length, name in b.labels]
    tune_page.align(a, b)
    assert b.bars == pytest.approx(a.bars[: len(b.bars)], abs=0.002)
    assert [name for _, _, name in b.labels] == ["Vamp", "A"]
    assert b.labels[1][0] == pytest.approx(a.labels[1][0], abs=0.002)
    assert 0 < len(b.bars) <= len(a.bars) and b.bars[-1] < b.seconds


def test_short_hit_between_two_looks_is_seen() -> None:
    hit = tune_page.Source(WALTZ, 1)
    hit.tick //= 4  # four calls in a frame: every fourth is looked at
    t = hit.tick
    hit.log = [(0, 1, 28), (0, 6, 0xF4), (0, 4, 0x20)]
    hit.log += [(41 * t, 4, 0x21), (42 * t, 4, 0x20), (400 * t, 4, 0x20)]
    events = hit.events(0)
    assert len(events) == 1
    assert events[0][0] == pytest.approx(41 * t / hit.clock, abs=0.02)


def test_levels() -> None:
    size = tune_page.sound.RATE // 20
    tone = np.sin(np.arange(10 * size) * 0.1)
    silent = np.full(10 * size, 0.3)  # a constant is no sound
    ((loud, half, none),) = tune_page.levels([[tone, tone / 2, silent]])
    assert len(loud) == len(half) == len(none) == 10
    assert set(none) == {"0"}
    assert "z" in loud and set(loud) <= {"y", "z"}
    assert set(half) <= {"t", "u"}  # 6 dB are 5 steps
    assert tune_page.levels([[silent]]) == [["0" * 10]]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_page_of_two_versions() -> None:
    pytest.importorskip("pyresidfp")
    page = tune_page.make([WALTZ, WALTZ], seconds=2, name="Waltz")
    data = data_of(page)
    assert [v["name"] for v in data["versions"]] == ["Original", "New"]
    assert data["versions"][0]["events"] == data["versions"][1]["events"]
    ids = re.findall(r'(?m)^<script id="(audio.*?)"', page)
    assert ids == [i for v in data["versions"] for i in (v["audio"], *v["parts"])]
    lengths = {len(text) for v in data["versions"] for text in v["levels"]}
    assert data["labels"] == []  # one section needs no name
    assert lengths <= {40, 41}  # 20 a second, and perhaps a rest
