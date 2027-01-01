"""Improve the phonemes of `peek6510.speech`, for everything that it will ever say. See README.md.

Import it in a pysess session: the recognisers stay loaded on the GPU."""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# For this process and for the workers that it starts
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "skills/peek-a-6510/scripts")]
os.environ |= {
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_HUB_DISABLE_PROGRESS_BARS": "1",
    "TOKENIZERS_PARALLELISM": "false",
    "TRANSFORMERS_VERBOSITY": "error",
}
if "pysess" in sys.modules:
    import pysess  # ty: ignore[import-not-found]

    if pysess.venv.current() is None:
        pysess.venv.use("speechlab")
    pysess.venv.install("torch", "transformers", "numpy", "scipy", "pyresidfp")

from .ideas import Change, Recipes, ab, focus, rank  # noqa: E402
from .search import evolve, exam, grade, learned, save, texts  # noqa: E402

__all__ = [
    "Change",
    "Recipes",
    "ab",
    "evolve",
    "exam",
    "focus",
    "grade",
    "learned",
    "rank",
    "save",
    "texts",
]
