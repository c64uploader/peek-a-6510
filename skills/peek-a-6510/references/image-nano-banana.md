# Nano Banana: Draw New C64 Pixel Art

Nano Banana, the image model of Google Gemini, can draw C64 pixel art that needs no conversion, when it gets two things: finished pixel art as style references, and a checkerboard canvas with one cell per C64 pixel. The pixels are then read from the drawing one by one.

Tool: [contrib/images/image_nano_banana.py](../contrib/images/image_nano_banana.py). It is not part of the library. The version is Nano Banana 3 (`gemini-nano-banana-3`).

**It costs money and sends the references to Google.** Ask the user before the first call, and agree on a budget.

## 1. Prepare

- **Key:** set `GEMINI_API_KEY`. Never print it.
- **References:** 5 multicolor pictures at their original size: 160x200, 320x200, or 384x272 with border. The tool has none. Use pixel art that you made or have permission to use.
  - Choose them for the subject: faces for a face, skies for a landscape, logos for a logo.
  - Do not commit or publish other people's pictures.

## 2. Draw

```python
import os, subprocess
pysess.import_file("<skill-dir>/scripts/peek6510")
pysess.import_file("<skill-dir>/contrib/images/image_nano_banana.py")
from image_nano_banana import NanoBanana, logo, scene

references = ["/path/to/references/picture1.png", ...]  # 5 files, in any folder
painter = NanoBanana("/tmp/drawings", budget=1.00)      # output folder, and dollars for all of it
train = scene("a black steam locomotive coming towards the viewer over a stone viaduct at sunset, "
              "steam lit yellow, orange and purple, mountains in blue haze behind.")
picture = painter.draw("train", train, references)      # about 20 seconds
picture.save("/tmp/train.prg")
```

A batch costs half. It took 2 to 4 minutes in tests, but Google promises only a day:

```python
batch = painter.submit({
    "peek": logo("PEEK", "Heavy rounded letters of polished gold with a dark horizon line in the reflections."),
    "poke": logo("POKE", "Tall letters of cracked ice with icicles below and a cold blue glow."),
}, logo_references)
pictures = painter.collect(batch, wait=60)              # {name: Picture}, or None: ask again later
```

- **Cost** in December 2026: about $0.07 for a picture, $0.034 in a batch. `painter.spent()` is the total, `costs.csv` in the folder has each picture. The tool stops before it goes over the budget.
- **A name is drawn once.** The same call again reads the file from the folder. Use a new name for another try.
- `painter.cancel(batch)` stops a batch.

## 3. Describe the picture

- Say what the subject is, where the light comes from, its colors, and what is behind. One big subject.
- Do not describe anything that you see in a reference: it comes back as a copy.
- Do not write sizes such as "160x200": the model takes them for the shape of the picture.

## 4. Check

1. **Look at it** at double size, and compare it with the references. Do not publish a picture that is close to one of them.
2. **Warning "not twice as wide as high":** the model drew other pixels than the C64 has, for example square ones. Details are lost and dithering can look uneven. Some of these pictures are still good.
3. **Black bars:** the model drew fewer pixels than 160x200.
4. Run it in VICE: `picture.diff(v.frame("inner")) == 0`.

Show the user the pictures and let them choose. When one is not good, draw it again under a new name. For small mistakes, edit `picture.pixels` and use `fit` ([image.md](./image.md) section 3).

Competitions have rules about AI: tell the user to check them, and to say that a picture is made with AI.

## 5. Test results

43 pictures were judged by eye without knowing how each was made:

| Way | Good | Bad dithering |
|---|---|---|
| **One picture, 5 references and the canvas** | 5 of 8 | 0 |
| One picture, 4 references on one sheet | 1 of 2 | 1 |
| Without the canvas | 1 of 7 | 4 |
| Four pictures in one image, to save money | 6 of 24 | 5 |

- 2K is needed: at 1K, 4 of 8 drawings had square pixels, at 2K none of 6.
- Four pictures in one image get large areas of even checkerboard, also when the prompt forbids it.
- More thinking costs more and was not better.
