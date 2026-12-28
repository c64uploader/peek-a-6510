# VIC-II Graphics Modes and How to Beat Their Limits

PAL 6569. Sources: `Bauer` for the chip, `NUFLIX` for NUFLI ([sources.md](./sources.md)). Open borders: [vic-borders.md](./vic-borders.md). Making the pictures: [image.md](./image.md).

## 1. Modes

Bits: ECM `$D011.6`, BMM `$D011.5`, MCM `$D016.4`. `scr` = screen RAM byte, `col` = color RAM nibble at `$D800`.

| ECM BMM MCM | Mode | Pixels | Colors |
|---|---|---|---|
| 0 0 0 | Text | 8x8 hires | `0` `$D021`, `1` `col` |
| 0 0 1 | Multicolor text | `col` < 8: hires, colors 0-7. `col` >= 8: 4x8 wide | `00` `$D021`, `01` `$D022`, `10` `$D023`, `11` `col & 7` |
| 0 1 0 | Hires bitmap | 320x200 | `0` `scr & 15`, `1` `scr >> 4`, per 8x8 cell |
| 0 1 1 | Multicolor bitmap | 160x200 | `00` `$D021`, `01` `scr >> 4`, `10` `scr & 15`, `11` `col`, per 4x8 cell |
| 1 0 0 | ECM text | 8x8 hires, 64 characters | `0` `$D021 + (scr >> 6)`, `1` `col` |
| 1 x x | Invalid, the other three | all black | still give sprite priority and collisions: use them to hide glitches |

Typical values: hires bitmap `$D011=$3B $D016=$C8`, multicolor bitmap `$3B $D8`, text `$1B $C8`.

## 2. Memory

- **Bank:** the VIC sees 16 KB, picked by the inverted bits 0-1 of `$DD00`: `%11` = `$0000`, `%10` = `$4000`, `%01` = `$8000`, `%00` = `$C000`.
- **`$D018`:** bits 4-7 = screen / `$0400`; bits 1-3 = characters / `$0800`; in bitmap modes only bit 3 counts: bitmap at `$0000` or `$2000`.
- **Character ROM hides RAM** from the VIC at `$1000-$1FFF` in banks 0 and 2. Keep bitmaps, screens and sprites out.
- **Color RAM** is one fixed 1000-nibble block. It cannot be switched, which limits every trick below.
- **Bitmap order:** 8 bytes down a cell, then the next cell. Byte of pixel `(x, y)` = `(y & ~7) * 40 + (x & ~7) + (y & 7)`.
- **Sprite pointers** are the last 8 bytes of the *current* screen (`+$3F8`), data = pointer * 64. Switching the screen switches them too.

## 3. Sprites

- 8 per line, 24x21, or 12x21 multicolor: `01` `$D025`, `10` own color `$D027+n`, `11` `$D026`. Expansion doubles pixels, not detail.
- Sprite 0 is in front. `$D01B` puts a sprite behind *foreground* pixels only: `1` in hires, `10` and `11` in multicolor. `01` counts as background, so choose which color gets which bit pair.
- The first line shows at Y register + 1. More than 8 sprites: move Y down after a sprite ends. Never more than 8 on one line.
- Cost: 2 cycles per sprite and line, and up to 3 more before a group of sprites.

## 4. The bad line: where all tricks start

The VIC reads 40 `scr` + `col` pairs only on a **bad line**: raster `$30-$F7` and `raster & 7 == $D011 & 7`. The CPU loses 40-43 of 63 cycles. The condition is checked in every cycle, so writing YSCROLL (`$D011` bits 0-2) makes or prevents bad lines at will.

| Trick | Do | Get |
|---|---|---|
| FLD | keep YSCROLL away from the raster | push the picture down, free CPU time |
| **FLI** | make every line bad, change `$D018` to the next of 8 screens | new `scr` colors on every line |
| Linecrunch | cancel a bad line before cycle 14 | scroll up by whole rows |
| DMA delay | start a bad line in cycles 15-53, from idle state | scroll sideways by whole characters |

**FLI bug:** the `$D011` write must not land before cycle 14, or the row counter resets. The VIC then reads `$FF` for the first 3 cells: the left 24 pixels are lost. Cover them with sprites or leave them black. DMA delay reads `$FF` in the same way.

## 5. More colors and detail

There are only 16 colors, on 9 brightness levels (5 on the first chips). Levels, dark to bright:
black | blue, brown | dark gray, red | purple, orange | gray, light blue | green, light red | light gray, cyan | yellow, light green | white.

- **Blending:** the two colors of one level mix cleanly, which gives 23 colors; 39 or 55 if you accept some pattern. PAL TVs also average the hue of neighboring lines.
- **Splits:** write `$D020-$D02E` during the display. Colors change per line, not per cell.

| Mode | Resolution, colors | Flicker | Price |
|---|---|---|---|
| Multicolor bitmap | 160x200, 4 per 4x8 | no | 10 KB, no CPU |
| Multicolor FLI | 160x200, 4 per 4x1; `col` still per 4x8 | no | 17 KB, most CPU in the picture, FLI bug |
| AFLI | 320x200, 2 per 8x1 | no | 16 KB, the same |
| NUFLI | 320x200, 3 per 8x2: hires FLI on every 2nd line over 6 wide sprites, 2 more on the FLI bug | no | about 23 KB, nearly all CPU |
| IFLI | two multicolor FLI pictures in turn, half a pixel apart | **yes** | twice the memory |
| Sprite overlay | hires detail or one more color where a sprite is | no | 2 cycles per sprite and line |

**What to choose.** Simulated error against plain multicolor on three paintings: hires +10%, a new `$D021` on every line 0%, multicolor FLI -3%, AFLI -4%, NUFLI -11% at best. At 160 pixels, even free choice of color gives only -3%. So:

1. Multicolor bitmap by default: the CPU stays free for music and effects.
2. Hires sprites on eyes, edges and highlights when detail is missing.
3. NUFLI for a still picture that owns the machine, with an existing converter (Mufflon, NUFLIX Studio).
