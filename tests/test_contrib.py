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
make_page = pytest.importorskip("make_page")

WALTZ = ROOT / "skills/peek-a-6510/examples/tunes/slow-waltz.tune"


def data_of(page: str) -> dict:
    found = re.search(r'(?ms)^<script id="data" type="application/json">(.*?)</script>$', page)
    assert found
    return json.loads(found[1])


def test_fill_leaves_the_rest_of_the_template() -> None:
    page = make_page.fill({"name": "A </script> & B"}, {"audio0": b"one", "audio0-1": b"two"})
    assert data_of(page) == {"name": "A </script> & B"}
    assert "<title>A &lt;/script&gt; &amp; B</title>" in page
    assert re.findall(r'(?m)^<script id="(audio.*?)"', page) == ["audio0", "audio0-1"]
    rest = '<script src="botdepot.js">'
    assert page.split(rest)[1] == make_page.TEMPLATE.read_text().split(rest)[1]


def test_events_are_the_notes_that_sound() -> None:
    waltz = make_page.Source(WALTZ, 20)
    notes = make_page.tune.load(WALTZ)
    for voice in range(3):
        events = waltz.events(voice)
        assert events
        assert all(a[0] + a[1] <= b[0] + 1e-3 for a, b in zip(events, events[1:], strict=False))
        first = next(n for n in notes.notes if n.voice == voice)
        start = notes.at(first.row) * notes.tick / waltz.clock
        assert events[0][0] == pytest.approx(start, abs=0.05)


@pytest.mark.parametrize("late", [0, 7])
def test_align_two_versions(late: int) -> None:
    a, b = make_page.Source(WALTZ, 20), make_page.Source(WALTZ, 20)
    a.log = [(cycle + late * a.tick, reg, value) for cycle, reg, value in a.log]
    make_page.align(a, b)
    n = 500
    assert (a.states()[:n] == b.states()[:n]).all()


def test_bars_move_with_the_sound() -> None:
    a, b = make_page.Source(WALTZ, 20), make_page.Source(WALTZ, 20)
    b.log = [(cycle + 100 * b.tick, reg, value) for cycle, reg, value in b.log]
    late = 100 * b.tick / b.clock
    b.bars = [bar + late for bar in b.bars]
    b.labels = [(start + late, length, name) for start, length, name in b.labels]
    make_page.align(a, b)
    assert b.bars == pytest.approx(a.bars[: len(b.bars)], abs=0.002)
    assert [name for _, _, name in b.labels] == ["Vamp", "A"]
    assert b.labels[1][0] == pytest.approx(a.labels[1][0], abs=0.002)
    assert 0 < len(b.bars) <= len(a.bars) and b.bars[-1] < b.seconds


def test_short_hit_between_two_looks_is_seen() -> None:
    hit = make_page.Source(WALTZ, 1)
    hit.tick //= 4  # four calls in a frame: every fourth is looked at
    t = hit.tick
    hit.log = [(0, 1, 28), (0, 6, 0xF4), (0, 4, 0x20)]
    hit.log += [(41 * t, 4, 0x21), (42 * t, 4, 0x20), (400 * t, 4, 0x20)]
    events = hit.events(0)
    assert len(events) == 1
    assert events[0][0] == pytest.approx(41 * t / hit.clock, abs=0.02)


def test_levels() -> None:
    size = make_page.sound.RATE // 20
    tone = np.sin(np.arange(10 * size) * 0.1)
    silent = np.full(10 * size, 0.3)  # a constant is no sound
    ((loud, half, none),) = make_page.levels([[tone, tone / 2, silent]])
    assert len(loud) == len(half) == len(none) == 10
    assert set(none) == {"0"}
    assert "z" in loud and set(loud) <= {"y", "z"}
    assert set(half) <= {"t", "u"}  # 6 dB are 5 steps
    assert make_page.levels([[silent]]) == [["0" * 10]]


def test_page_without_sound(tmp_path: Path) -> None:
    (tmp_path / "b.json").write_text('[[[5, 1, 2, "test"], [0, 5, 1, "build"]]]')
    versions = [
        {"name": "Before", "events": [[[0, 4, 1, "build"]]]},
        {"name": "After", "events": "b.json"},
    ]
    spec = {"name": "Build", "lanes": ["CI"], "versions": versions, "unit": "GB"}
    data = data_of(make_page.make(spec, tmp_path))
    assert data["unit"] == "GB" and [v["seconds"] for v in data["versions"]] == [4, 6]
    assert data["versions"][1]["events"] == [[[0, 5, 1, "build"], [5, 1, 2, "test"]]]
    assert not any("audio" in v or "levels" in v for v in data["versions"])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"title": "X"}, "unknown title"),
        ({"versions": []}, "one or two"),
        ({"versions": [{"events": [[], []]}]}, "each of the 1 lanes"),
        ({"versions": [{"events": [[[0, 1]]]}]}, "is not"),
        ({"versions": [{"events": [[["a", 1, 2]]]}]}, "is not"),
        ({"versions": [{"events": [[[0, 1, ""]]]}]}, "is not"),
        ({"versions": [{"events": [[5]]}]}, "is not"),
        ({"versions": [{"events": [5]}]}, "is not"),
        ({"lanes": []}, "1 to 6"),
        ({"versions": [{"events": [[]], "audio": "none.wav"}]}, "no such file"),
        ({"versions": [{"events": [[]], "parts": ["a.wav"]}]}, "needs audio"),
        ({"versions": [{"events": [[[0, 1, 2]]]}] * 2}, "name missing"),
        ({"labels": {"A": "B"}}, "only a tune"),
    ],
)
def test_mistakes_in_the_json(change: dict, message: str, tmp_path: Path) -> None:
    spec = {"name": "X", "lanes": ["A"], "versions": [{"events": [[[0, 1, 2]]]}]}
    make_page.make(spec, tmp_path)
    with pytest.raises(ValueError, match=message):
        make_page.make(spec | change, tmp_path)


def test_labels_of_a_tune() -> None:
    sections = [(0.0, 2.0, "A"), (2.0, 3.0, "B")]
    assert make_page.named(None, sections) == sections
    assert make_page.named(None, sections[:1]) == []
    assert make_page.named({"B": "2: soft"}, sections)[1] == (2.0, 3.0, "2: soft")
    assert make_page.named([[0, 1, "x"]], sections) == [[0, 1, "x"]]
    with pytest.raises(ValueError, match="unknown C"):
        make_page.named({"C": "x"}, sections)


def test_readme_names_every_field() -> None:
    text = (make_page.TEMPLATE.parent / "README.md").read_text()
    fields = make_page.FIELDS | make_page.LOOK | {"tune", "events", "audio", "parts"}
    assert [field for field in sorted(fields) if f"| `{field}` |" not in text] == []
    for block in re.findall(r"(?s)```json\n(.*?)```", text):
        spec = json.loads(block)
        assert spec.keys() <= make_page.FIELDS | make_page.LOOK


needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


@needs_ffmpeg
def test_page_of_two_tunes() -> None:
    pytest.importorskip("pyresidfp")
    versions = [{"name": name, "tune": WALTZ.name} for name in ("Before", "After")]
    page = make_page.make({"name": "Waltz", "seconds": 2, "versions": versions}, WALTZ.parent)
    data = data_of(page)
    assert [v["name"] for v in data["versions"]] == ["Before", "After"]
    assert data["versions"][0]["events"] == data["versions"][1]["events"]
    ids = re.findall(r'(?m)^<script id="(audio.*?)"', page)
    assert ids == [i for v in data["versions"] for i in (v["audio"], *v["parts"])]
    assert data["labels"] == []  # one section needs no name
    lengths = {len(text) for v in data["versions"] for text in v["levels"]}
    assert lengths <= {40, 41}  # 20 a second, and perhaps a rest


@needs_ffmpeg
def test_page_with_sound_files(tmp_path: Path) -> None:
    tone = np.sin(np.arange(make_page.sound.RATE) * 0.1) / 2
    for name in ("all", "a", "b"):
        make_page.sound.write_wav(tmp_path / f"{name}.wav", tone)
    version = {"events": [[[0, 1, 1]], []], "audio": "all.wav", "parts": ["a.wav", "b.wav"]}
    spec = {"name": "Talk", "lanes": ["Anna", "Ben"], "versions": [version]}
    ((v),) = data_of(make_page.make(spec, tmp_path))["versions"]
    assert (v["audio"], v["parts"], v["seconds"]) == ("audio0", ["audio0-0", "audio0-1"], 1)
    assert [len(text) for text in v["levels"]] == [20, 20]
