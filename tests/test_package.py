"""The package as a skill folder and as an installed library."""

import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from peek6510 import _deps, vice

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "peek-a-6510" / "scripts"


def python(code: str) -> subprocess.CompletedProcess[str]:
    """Run without any installed packages, like a copied skill folder."""
    code = f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); {code}"
    return subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)


def test_extras_match_the_modules() -> None:
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    assert extras == {m: list(r.values()) for m, r in _deps.REQUIREMENTS.items()}


def test_vice_needs_only_the_standard_library() -> None:
    done = python("from peek6510 import vice; print(vice.Vice.__name__)")
    assert done.stdout.strip() == vice.Vice.__name__, done.stderr


@pytest.mark.parametrize("module", ["image", "sound"])
def test_missing_packages_say_what_to_install(module: str) -> None:
    done = python(f"from peek6510 import {module}")
    assert f'pip install "peek-a-6510[{module}]"' in done.stderr


def test_sound_engine_is_loaded_when_used(monkeypatch: pytest.MonkeyPatch) -> None:
    np = pytest.importorskip("numpy")
    from peek6510 import sound

    class Silence:
        def __init__(self, chip: int, clock: int) -> None: ...

        def run(self, dump: Sequence[tuple[int, int, int]], end: int) -> Any:
            return np.zeros(end)

        def read(self, reg: int) -> int:
            return 0

    monkeypatch.setattr(_deps, "find_spec", lambda name: None)  # nothing is installed
    assert len(sound.render([(0, 0, 1)], engine=Silence, end=7)) == 7
    with pytest.raises(ModuleNotFoundError, match="residfp"):
        sound.render([(0, 0, 1)], end=7)
