"""Write down the words in each .npy file of a folder. `hearing.py` runs it with mlx-whisper."""

import json
import sys
from pathlib import Path

import mlx_whisper  # ty: ignore[import-not-found]
import numpy as np

folder = Path(sys.argv[1])
heard: dict[str, list[str]] = {}
for model in ("small.en", "medium.en"):
    for file in sorted(folder.glob("*.npy")):
        answer = mlx_whisper.transcribe(
            np.load(file),
            path_or_hf_repo=f"mlx-community/whisper-{model}-mlx",
            language="en",
            temperature=0,
            condition_on_previous_text=False,
        )
        heard.setdefault(file.stem.rsplit("-", 1)[0], []).append(answer["text"].strip())
(folder / "heard.json").write_text(json.dumps(heard))
