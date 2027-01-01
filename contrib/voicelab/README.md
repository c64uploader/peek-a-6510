# voicelab

Changes how `peek6510.voice` makes each sound (S, K, EE, ...), and measures if it became clearer. The result is in the library, for all texts: **you do not need this to speak, to sing or to write a song**, only to change the voice itself.

> **Heavy:** `evolve` keeps the GPU and 7 processor cores busy, about 3 minutes for each round. Agents: ask the user before you run it.

Needs a Mac with Apple silicon and [pysess](https://github.com/tsaarni/pysess). The first start installs PyTorch and downloads two speech models.

```bash
pysess new -n voicelab -t 600 -c 'pysess.import_file("contrib/voicelab"); from voicelab import *'
pysess exec voicelab -t 100 -c 'check()'     # then the calls below in the same way
pysess kill voicelab
```

## 1. Measure

```
>>> check()
(0.571, 0.797)
```

Two grades from 0 to 1: how clear the single sounds are, and how sure a speech recogniser is of the right words. Compare them only with each other: they are not percent of understood words.

```
>>> rank(texts("check"), worst=3)
V  first  0.01 n=  3 as n2 w1
F  end    0.01 n=  2 as θ1 d1
P  end    0.02 n=  5 as d2 -1 n1 t1
```

The weakest sounds first. Line 1: V at the start of a word has the grade 0.01; it occurs 3 times, and was heard twice as n and once as w. `-` is not heard at all. With a small `n` the grade is mostly luck.

## 2. Try an idea for one sound

```
>>> focus("SH", {"now": None, "short": Recipes(before={"SH": "sh:5"})}, ["ship", "show"])
now              SH 0.88  all 0.598  word 0.012  as ʃ2
short            SH 0.27  all 0.530  word 0.001  as iː1 f1
```

The idea is worse: SH, all sounds and the word went down. Use ten or more words. If an idea is better, compare it on whole sentences:

```
>>> ab({"slow": Patch(say={"slow": 1.2})}, texts("train"))
now              sounds 0.645         words 0.790
slow             sounds -0.013 ±0.016  words +0.005 ±0.008
```

A change smaller than twice its ± is no result, as here.

## 3. Search the numbers

After a new recipe, its numbers can be searched: `r = evolve(learned(), rounds=3)`. From nothing it goes like this, which is how the numbers in the library were found:

```
>>> check({})
(0.381, 0.669)
>>> r = evolve({}, rounds=5)
round 1: 49 numbers changed; check (0.457, 0.72)
round 2: 44 numbers changed; check (0.504, 0.754)
round 3: 33 numbers changed; check (0.528, 0.772)
round 4: 30 numbers changed; check (0.535, 0.77)
round 5: 30 numbers changed; check (0.545, 0.778)
```

Stop when two rounds bring less than 0.01. For singing: `learned("sung")`, `evolve(..., sung=True)`.

## 4. Put it into the voice

The lab changes nothing in the library by itself. The voice is made from two files in [`peek6510/voice`](../../skills/peek-a-6510/scripts/peek6510/voice/):

| Result | Goes to | How |
|---|---|---|
| A better recipe from `focus` or `ab` | `sounds.py` | Edit the recipe by hand, in `before()` or `after()` |
| Better numbers from `evolve` | `learned.json` | `save(r[5])` writes the numbers of round 5; `save(r[5], "sung")` those for singing |

Every `say` and `sing` in a new Python session uses them. A finished `.tune` keeps its old sounds until its song is built again. Then run `uv run --all-extras pytest tests/test_voice.py`, and the final test. To go back: `git checkout` the two files.

## 5. Final test

`exam("/tmp/exam.tune")` prints the percent of understood words in lines that are used nowhere else: 86 % now. Never tune with these lines.
