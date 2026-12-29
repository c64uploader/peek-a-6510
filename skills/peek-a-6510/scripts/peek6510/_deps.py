"""Optional packages, installed on first use inside pysess."""

from __future__ import annotations

import importlib
from importlib.util import find_spec

VENV = "peek-a-6510"
# Extra in pyproject.toml -> {import name: requirement}.
REQUIREMENTS = {
    "image": {"numpy": "numpy>=2", "PIL": "pillow>=11"},
    "sound": {"numpy": "numpy>=2"},
    "psid": {"py65": "py65>=1.2"},
    "residfp": {"pyresidfp": "pyresidfp"},
}


def require(extra: str) -> None:
    """Make the packages of `extra` importable, or say how to install them.

    Call it as late as possible: at import only for what the whole module needs, otherwise in the
    function or class that uses the package."""
    packages = REQUIREMENTS[extra]
    if not _missing(packages):
        return
    try:
        import pysess  # ty: ignore[import-not-found]
    except ImportError:
        raise ModuleNotFoundError(
            f'No module {", ".join(_missing(packages))}: pip install "peek-a-6510[{extra}]"'
        ) from None
    if pysess.venv.current() is None:
        pysess.venv.use(VENV)
        importlib.invalidate_caches()
    if missing := _missing(packages):
        pysess.venv.install(*(packages[name] for name in missing))
        importlib.invalidate_caches()


def _missing(packages: dict[str, str]) -> list[str]:
    return [name for name in packages if find_spec(name) is None]
