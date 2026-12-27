"""Check peek-a-sid in headless VICE: every tick of the engine test songs against a
model of their score, timing, NMI safety, filter FM, and "Clockwork SID" on both chips:
cycles of every tick, movement changes, SPACE, and recordings of each movement."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE.parents[2] / "scripts"))
import vice_driver as vd  # noqa: E402

PAL_HZ = 985248
# VICE's "Joyport I/O simulation" device drives $DC01 with raw, active-low levels.
# Port 1 fire shares bit 4 with SPACE, so it exercises the real CIA1 keyboard path.
JOYPORT = ("-controlport1device", "37")
SPACE_UP, SPACE_DOWN = 0x1F, 0x0F
TITLES = ("ENGINE FEATURES", "ENGINE LOAD TEST")
# song_proto.inc: title, steps, ticks per step, cycle limit of synth_tick (with FM NMIs)
PROTO = (("A: VOWEL CHOIR", 64, 36, 2000), ("B: FILTER FM", 64, 32, 3500),
         ("C: BRASS AND TIMPANI", 128, 20, 2000))
# song_clockwork.inc: title, ticks until filter FM (0 = none), ticks until the next movement
SHOWCASE = (("I. FUNERAL BRASS", 0, 5120), ("II. SURREAL CHOIR", 0, 4608),
            ("III. MODULAR AUTOMATON", 3072, 4096), ("IV. GRAND FINALE", 0, 5680))
SHOWCASE_TITLES = tuple(m[0] for m in SHOWCASE)


def zp(name: str) -> int:
    """Zero-page address of a defs.inc symbol."""
    m = re.search(rf"^{name}\s*=\s*ZP_BASE \+ (\d+)", (SOURCE / "defs.inc").read_text(), re.M)
    if m is None:
        raise RuntimeError(f"{name} not found in defs.inc")
    return 0x02 + int(m.group(1))


def freq_table() -> list[int]:
    text = (SOURCE / "freqs.inc").read_text()
    lo, hi = (
        [int(b, 16) for b in re.findall(r"\$([0-9a-f]{2})", part)]
        for part in text.split("freq_lo:")[1].split("freq_hi:")
    )
    return [a | b << 8 for a, b in zip(lo, hi)]


def build(out: Path, song: str = "") -> tuple[Path, Path]:
    """Build the showcase, or with song="TEST" or "PROTO" one of the other song files."""
    out.mkdir(parents=True, exist_ok=True)
    name = song.lower() or "peek_a_sid"
    prg, lbl = out / f"{name}.prg", out / f"{name}.lbl"
    done = subprocess.run(
        ["cl65", "-g", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__",
         *(("-Wa", f"-D,SONG_{song}=1") if song else ()), "-Ln", str(lbl), "-o", str(prg), "peek_a_sid.s"],
        cwd=SOURCE, capture_output=True, text=True,
    )
    if done.returncode or done.stdout or done.stderr:
        raise RuntimeError(f"build not clean:\n{done.stdout}{done.stderr}")
    return prg, lbl


def boot(prg: Path, lbl: Path, **launch: object) -> vd.Vice:
    extra = (*JOYPORT, *launch.pop("extra_args", ()))
    v = vd.Vice.launch(headless=True, extra_args=extra, **launch)
    try:
        v.joy(1, SPACE_UP)
        v.load_symbols(str(lbl), clear=True)
        v.autostart(str(prg))
        v.until("main_loop", timeout=20)
    except BaseException:
        v.quit()
        raise
    return v


# ---------------------------------------------------------------------------
# Song 0, written independently of song_test.inc: (steps, kind, note, instrument)
# ---------------------------------------------------------------------------
THEME = [(2, "hard", 36), (2, "legato", 43), (2, "hard", 41), (2, "legato", 39),
         (4, "hard", 38), (2, "hard", 35), (2, "release", None)]
CANON_DELAY = 4
DRUMS = [(2, "hard", 12, "timpani"), (2, "hard", 12, "timpani"), (2, "hard", 7, "timpani"),
         (2, "hard", 12, "timpani"), (2, "hard", 12, "abs"), (2, "hard", 12, "abs"),
         (4, "rest", None, None),
         (6, "hard", 48, "chord"), (4, "hard", 48, "flourish"), (4, "hard", 36, "hyper"),
         (2, "release", None, None),
         (2, "hard", 36, "swell"), (2, "release", None, None), (2, "legato", 36, "swell"),
         (2, "release", None, None), (2, "legato", 36, "swell"), (6, "release", None, None)]
INSTRUMENTS = {  # waveform, AD, SR, detune factor
    "lead": (0x20, 0x09, 0xB8, 10), "canon": (0x40, 0x09, 0xB8, -12),
    "timpani": (0x10, 0x00, 0xC9, 0), "abs": (0x10, 0x00, 0xC9, 15),
    "chord": (0x40, 0x0A, 0xA9, 0), "flourish": (0x40, 0x09, 0xA9, 8),
    "hyper": (0x40, 0x09, 0xA9, 0), "swell": (0x20, 0xC0, 0xFF, 10),
}
STEPS = 48


def step_ticks() -> list[int]:
    """Tick number of every step: 24 ticks/step, 18 from step 8, 24 again from 30."""
    ticks = [12]
    for step in range(STEPS):
        ticks.append(ticks[-1] + (18 if 8 <= step < 30 else 24))
    return ticks


def score() -> list[list[tuple[int, int, str, int | None, str | None]]]:
    """Per voice: (start step, end step, kind, note, instrument)."""
    def lay(events, step, transpose=0, inst=None):
        out = []
        for event in events:
            steps, kind, note = event[:3]
            out.append((step, step + steps, kind, None if note is None else note + transpose,
                        inst or event[3]))
            step += steps
        return out

    lead = [e for i, t in enumerate((0, 12, 0)) for e in lay(THEME, 16 * i, t, "lead")]
    canon = lay(THEME, CANON_DELAY, -12, "canon") + lay(THEME, 16 + CANON_DELAY, 0, "canon")
    return [lead, canon, lay(DRUMS, 0)]


def check_score(rows: dict[int, tuple[list[int], int]]) -> dict[str, object]:
    """Compare SID registers after every tick with the score."""
    freqs, at = freq_table(), step_ticks()
    checked = {"hard_restarts": 0, "legatos": 0, "releases": 0, "table_ticks": 0}
    cents: dict[str, list[float]] = {}

    def reg(tick: int, voice: int) -> tuple[int, int, int, int, int]:
        r = rows[tick][0][7 * voice:7 * voice + 7]
        return r[0] | r[1] << 8, r[2] | r[3] << 8, r[4], r[5], r[6]

    def need(ok: bool, voice: int, tick: int, what: str) -> None:
        if not ok:
            f, pw, ctrl, ad, sr = reg(tick, voice)
            raise AssertionError(f"voice {voice} tick {tick}: {what}; "
                                 f"freq {f} ctrl ${ctrl:02x} AD ${ad:02x} SR ${sr:02x}")

    for voice, events in enumerate(score()):
        for i, (start, end, kind, note, inst) in enumerate(events):
            t, stop = at[start], at[end]
            next_hard = i + 1 < len(events) and events[i + 1][2] == "hard"
            last = stop - (9 if next_hard or end == STEPS else 1)  # before the next gate-off
            if kind == "rest":
                continue
            if kind == "release":
                for tick in range(t, last + 1):
                    need(not reg(tick, voice)[2] & 1, voice, tick, "released note is gated")
                checked["releases"] += 1
                continue
            wave, ad, sr, k = INSTRUMENTS[inst]
            if kind == "hard":
                if voice != 1 or i:
                    need(start == 0 or reg(t - 9, voice)[3:] != (0, 0), voice, t - 9,
                         "hard restart began too early")
                for tick in range(t - 8, t):
                    _, _, ctrl, a, s = reg(tick, voice)
                    need((ctrl & 1, a, s) == (0, 0, 0), voice, tick, "no hard restart")
                need(reg(t, voice)[2:] == (0x09, ad, sr), voice, t, "no gate+test")
                checked["hard_restarts"] += 1
            else:
                checked["legatos"] += 1
            for tick in range(t + (kind == "hard"), last + 1):
                f, _, ctrl, a, s = reg(tick, voice)
                need(ctrl & 1 == 1 and (a, s) == (ad, sr), voice, tick, "note not held")
                n = tick - t - 1  # ticks since the first table row
                detune = lambda base: k * base / 1024  # noqa: E731
                want, want_wave = freqs[note] + detune(freqs[note]), wave | 1
                if inst == "timpani":
                    if n < 12:  # falling onto the note
                        need(f > freqs[note], voice, tick, "timpani does not fall")
                        continue
                    need(f == freqs[note], voice, tick, "timpani out of tune")
                elif inst == "abs":
                    if n < 4:
                        continue
                    need(f == freqs[7], voice, tick, "absolute pitch wrong")
                elif inst == "chord":
                    want = freqs[note + (0, 3, 7)[n // 4 % 3]]
                elif inst == "flourish" and n < 6:
                    want, want_wave = freqs[note + (12, 7)[n // 3]] + detune(freqs[note]), 0x21
                elif inst == "hyper":
                    want = freqs[note + (0, 12, 19)[n % 3]]
                    want_wave = 0x21 if n % 3 == 2 else wave | 1
                elif inst == "canon" and tick != last:
                    continue  # gliding
                if inst in ("chord", "flourish", "hyper"):
                    checked["table_ticks"] += 1
                if inst != "abs":
                    need(abs(f - want) <= 2, voice, tick, f"pitch, wanted {want:.1f}")
                    need(ctrl == want_wave, voice, tick, f"waveform, wanted ${want_wave:02x}")
                if tick == last and inst in ("lead", "canon"):
                    cents.setdefault(inst, []).append(1731.2 * (f / freqs[note] - 1))
            if inst == "chord":  # tables must not stop the PWM LFO
                widths = {reg(tick, voice)[1] for tick in range(t + 1, last)}
                need(len(widths) > 20, voice, t, f"PWM stopped: {len(widths)} widths")

    # Canon: voice 1 starts every note of voice 0 CANON_DELAY steps later.
    onset = [[start for start, _, kind, _, _ in part if kind == "hard"] for part in score()]
    heard = [[tick for tick in range(12, at[36]) if reg(tick, v)[2] == 0x09] for v in (0, 1)]
    for v in (0, 1):
        if heard[v] != [at[s] for s in onset[v] if s < 36]:
            raise AssertionError(f"voice {v} onsets {heard[v]}")
    if [at.index(x) - CANON_DELAY for x in heard[1]] != [at.index(x) for x in heard[0]
                                                        if at.index(x) + CANON_DELAY < 36]:
        raise AssertionError("canon is not a delayed copy")

    # Real envelope of voice 2 (ENV3): silent before each restart, same start delay after.
    env = {tick: row[1] for tick, row in rows.items()}
    drums = [at[s] for s, _, kind, _, inst in score()[2] if kind == "hard" and inst in ("timpani", "abs")]
    delays = set()
    for t in drums:
        need(env[t - 1] == 0, 2, t - 1, f"envelope {env[t - 1]} before the note")
        delays.add(next(n for n in range(12) if env[t + n] > 200))
    if len(delays) != 1 or max(delays) > 1:
        raise AssertionError(f"late or uneven attacks (ADSR delay bug): {delays} ticks")
    # Drawn swell: attack, hold while released, climb on from there.
    a, b, c, d, e = (env[at[s] - 1] for s in (34, 36, 38, 40, 42))
    if not (30 < a and a - 4 <= b <= a and c > b + 30 and c - 4 <= d <= c and e > d + 30):
        raise AssertionError(f"swell envelope {(a, b, c, d, e)}")
    return checked | {
        "detune_cents": {k: [round(min(v), 1), round(max(v), 1)] for k, v in cents.items()},
        "swell_env": [a, b, c, d, e],
        "attack_delay_ticks": delays.pop(),
    }


def press_space(v: vd.Vice, song: int, tick_lo: int, titles: tuple[str, ...] = TITLES) -> None:
    """Bounce, hold for over a second, release: must advance exactly one song."""
    v.until("poll_space", cond=f"@cpu:${zp('TICK_LO'):04x} == ${tick_lo:02x}", timeout=20)
    for level, frames in ((SPACE_DOWN, 1), (SPACE_UP, 1), (SPACE_DOWN, 60), (SPACE_UP, 10)):
        v.joy(1, level)
        v.step_frames(frames)
    check_title(v, song, titles)


def check_title(v: vd.Vice, song: int, titles: tuple[str, ...] = TITLES) -> None:
    # Until SPACE_UP is set, the simulated port holds all keys down, SHIFT+C= included,
    # so boot may end up in the lowercase charset.
    lines = str(v.screen_text()).upper().splitlines()
    if titles[song] not in lines[12] or "PRESS SPACE" not in lines[14]:
        raise AssertionError(f"expected song {titles[song]!r}, screen shows {lines[12:15]!r}")


def call(v: vd.Vice, routine: str, a: int = 0) -> None:
    """JSR to a routine from the main loop."""
    v.until("main_loop")
    pc, sp = v.symbols["main_loop"], v.regs()["SP"]
    v.poke(0x0100 + sp - 1, [(pc - 1) & 0xFF, (pc - 1) >> 8])
    v.set_reg(sp=sp - 2, a=a, pc=routine)
    v.until("main_loop")


def check_score_in_vice(prg: Path, lbl: Path) -> dict[str, object]:
    # VICE only runs the SID (ENV3, OSC3) while it renders sound.
    v = boot(prg, lbl, warp=False, sound=str(prg.with_name("score.wav")))
    try:
        tick_at, env_at = zp("TICK_LO"), zp("HW_ENV3")
        read = lambda v, _: (  # noqa: E731
            v.u16(tick_at), v.mem(0xD400, 25, bank="io"), v.u8(env_at))
        rows = v.collect("irq_done", read, count=step_ticks()[-1] + 1, timeout=100)
    finally:
        v.quit()
    # synth_tick latches ENV3 first, so each value belongs to the end of the tick before.
    by_tick = {tick: (list(r), later[2]) for (tick, r, _), later in zip(rows, rows[1:])}
    if sorted(by_tick) != list(range(min(by_tick), max(by_tick) + 1)) or min(by_tick) > 2:
        raise AssertionError("ticks missing from the trace")
    return check_score(by_tick)


def check_attacks(prg: Path, lbl: Path) -> dict[str, object]:
    """Hard restarts under load: ENV3 is silent before every note and starts at once."""
    v = boot(prg, lbl, warp=False, sound=str(prg.with_name("attacks.wav")))
    try:
        press_space(v, 1, 100)
        hr_at, env_at = zp("V_HR_STATE") + 2, zp("HW_ENV3")
        rows = v.collect("irq_done", lambda v, _: (v.u8(hr_at), v.u8(env_at)),
                         count=1600, timeout=100)
    finally:
        v.quit()
    starts = [i for i, (state, _) in enumerate(rows) if state == 1 and 1 <= i < len(rows) - 12]
    before = [rows[i][1] for i in starts]  # latched just before gate+test
    delays = [next((n for n in range(12) if rows[i + 1 + n][1] > 180), 12) for i in starts]
    result = {"notes": len(starts), "late": sum(d > 0 for d in delays), "max_env_before": max(before)}
    if len(starts) < 60 or result["late"] or result["max_env_before"]:
        raise AssertionError(f"hard restart: {result}")
    return result


def check_timing_and_nmi(prg: Path, lbl: Path) -> dict[str, object]:
    result: dict[str, object] = {}
    v = boot(prg, lbl, warp=False, sound=str(prg.with_name("timing.wav")))
    try:
        for song in (0, 1):
            check_title(v, song)
            # Song 0 repeats after ~1100 ticks, song 1 after 96.
            tick = v.perf("synth_tick", count=1150 if song == 0 else 500, timeout=100)
            period = v.perf("irq_200hz", "irq_200hz", count=200, timeout=60)
            result[f"song{song}_synth_tick_max"] = tick.max
            result[f"song{song}_irq_period"] = [period.min, period.max]
            if tick.max >= 2000:
                raise AssertionError(f"song {song}: synth_tick takes {tick.max} cycles")
            if period.max > 4914 * 1.5:
                raise AssertionError(f"song {song}: missed IRQ, period {period.max}")
            press_space(v, 1 - song, (5, 250)[song])
        v.keys(" ")  # the driver's KEYBOARD_FEED path
        v.step_frames(10)
        check_title(v, 1)
        press_space(v, 0, 60)

        # An NMI while FM is off must be harmless. RESTORE uses the same vector.
        safe = v.symbols["nmi_safe"]
        if v.u16(0xFFFA, bank="ram") != safe:
            raise AssertionError("$FFFA does not point to nmi_safe")
        v.until("main_loop")
        v.poke(0xDD04, [0x00, 0x10], bank="io")
        v.poke(0xDD0D, [0x81], bank="io")
        v.poke(0xDD0E, [0x19], bank="io")  # one shot
        v.until("nmi_safe", timeout=5)
        v.until("irq_done", hits=20, timeout=5)

        # Filter FM. Leaves CIA2 with an unacknowledged NMI from above: enable must cope.
        depth = 96
        call(v, "build_fmtab", a=depth)
        table = list(v.mem(0xCF00, 256, bank="ram"))
        if table != [i * depth >> 8 for i in range(256)]:
            raise AssertionError("fmtab is wrong")
        call(v, "enable_filter_fm")
        cut = v.collect("nmi_safe", lambda v, _: v.mem(0xD415, 2, bank="io"), count=300, timeout=20)
        if len({c[1] for c in cut}) < 20 or any(c[0] for c in cut):
            raise AssertionError(f"FM does not own $D415/$D416: {cut[:20]}")
        nmi = v.perf("nmi_filter_fm", "nmi_filter_fm", count=300, timeout=20)
        result["fm_period_avg"] = round(nmi.avg, 1)
        if abs(nmi.avg - 160) > 1:
            raise AssertionError(f"FM NMI period {nmi.avg}")
        base = v.collect("irq_done", lambda v, _: v.u8(zp("FM_BASE")), count=200, timeout=20)
        if len(set(base)) < 10 or max(base) > 255 - depth:
            raise AssertionError(f"FM_BASE does not follow the filter: {sorted(set(base))}")
        fm_tick = v.perf("synth_tick", count=200, timeout=30)
        fm_irq = v.perf("irq_200hz", "irq_200hz", count=100, timeout=30)
        result["fm_synth_tick_max"], result["fm_irq_period_max"] = fm_tick.max, fm_irq.max
        if fm_tick.max >= 3500 or fm_irq.max > 4914 * 1.5:
            raise AssertionError("filter FM overloads the CPU")

        # The next song must stop it.
        press_space(v, 1, 100)
        if v.u8(zp("FM_ACTIVE")) or v.u16(0xFFFA, bank="ram") != safe:
            raise AssertionError("SPACE left filter FM on")
        if not v.u8(0xD011, bank="io") & 0x10:
            raise AssertionError("the screen is still off after filter FM")
        try:
            v.until("nmi_safe", timeout=1)
        except Exception:  # expected: no NMI any more
            if v.is_running:
                v.halt()
            v.clear_all()
        else:
            raise AssertionError("CIA2 still sends NMIs")
        v.until("irq_done", hits=20, timeout=5)
    finally:
        v.quit()
    return result


def loudness(wav: Path) -> tuple[float, float]:
    """Mean and peak level in dB."""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True).stderr
    mean, peak = (re.search(rf"{n}_volume:\s*(-?[\d.]+) dB", log) for n in ("mean", "max"))
    return float(mean.group(1)), float(peak.group(1))


def check_prototypes(prg: Path, lbl: Path, chip: int) -> dict[str, object]:
    """One full loop of each prototype: cycles of every tick, missed ticks, sound."""
    name = "8580" if chip else "6581"
    titles = tuple(p[0] for p in PROTO)
    wav, marks, result = prg.with_name(f"proto-{name}.wav"), [], {}
    v = boot(prg, lbl, warp=False, sound=str(wav), extra_args=("-sidmodel", str(chip)))

    def now() -> tuple[int, int]:
        v.until("irq_done")
        return v.u16(zp("TICK_LO")), v._cpu_cycle()

    try:
        for song, (title, steps, ticks, limit) in enumerate(PROTO):
            check_title(v, song, titles)
            tick0, cycle0 = now()
            perf = v.perf("synth_tick", count=steps * ticks, timeout=100)
            tick1, cycle1 = now()
            missed = round((cycle1 - cycle0) / 4914) - (tick1 - tick0)
            marks.append((cycle0 / PAL_HZ, cycle1 / PAL_HZ, tick0))
            result[title] = {"synth_tick_max": perf.max, "missed_ticks": missed, "first_tick": tick0}
            if perf.max >= limit or missed:
                raise AssertionError(f"{title}: {result[title]}")
            press_space(v, (song + 1) % len(PROTO), 100, titles)
        end = v._cpu_cycle() / PAL_HZ
    finally:
        v.quit()
    for (title, *_), (start, stop, _) in zip(PROTO, marks):
        part = prg.with_name(f"proto-{title[0]}-{name}.wav")
        result[title] |= cut(wav, part, start - end, stop - start)
    return result


def cut(wav: Path, part: Path, start: float, seconds: float) -> dict[str, object]:
    """Copy a part of a recording, draw its spectrogram and check its level. The start
    counts back from the end: boot runs in warp and is not recorded."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
        capture_output=True, text=True, check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{float(probe.stdout) + start:.4f}",
                    "-t", f"{seconds:.4f}", "-i", str(wav), str(part)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(part), "-lavfi",
                    "showspectrumpic=s=1200x400:legend=0:scale=log:fscale=log:start=40:stop=12000",
                    str(part.with_suffix(".png"))], check=True)
    mean, peak = loudness(part)
    if not (mean > -30 and peak < 0):
        raise AssertionError(f"{part.name}: level {mean} dB, peak {peak} dB")
    return {"mean_db": mean, "max_db": peak, "wav": part.name}


def check_movement(prg: Path, lbl: Path, chip: int, song: int) -> dict[str, object]:
    """Every tick of one movement and of the first second of the next one."""
    title, fm_at, ticks = SHOWCASE[song]
    chip_name = "8580" if chip else "6581"
    wav = prg.with_name(f"raw-{song + 1}-{chip_name}.wav")
    v = boot(prg, lbl, warp=False, sound=str(wav), extra_args=("-sidmodel", str(chip)))

    def now() -> tuple[int, int]:
        v.until("irq_done")
        return v.u16(zp("TICK_LO")), v._cpu_cycle()

    try:
        for skip in range(song):
            press_space(v, skip + 1, 40, SHOWCASE_TITLES)
        check_title(v, song, SHOWCASE_TITLES)
        tick0, cycle0 = now()
        worst = v.perf("synth_tick", count=(fm_at or ticks) - 40 - tick0, timeout=200).max
        fm_worst = v.perf("synth_tick", count=ticks - fm_at, timeout=60).max if fm_at else 0
        check_title(v, song, SHOWCASE_TITLES)
        change = v.perf("synth_tick", count=240, timeout=60)
        tick1, cycle1 = now()
        check_title(v, (song + 1) % len(SHOWCASE), SHOWCASE_TITLES)
        if v.u8(zp("FM_ACTIVE")) or not v.u8(0xD011, bank="io") & 0x10:
            raise AssertionError(f"{title}: filter FM is still on in the next movement")
        end = v._cpu_cycle()
    finally:
        v.quit()
    result = {"synth_tick_max": max(worst, change.max), "fm_synth_tick_max": fm_worst,
              "first_tick": tick0,
              "ticks": tick1 - tick0,
              "missed_ticks": round((cycle1 - cycle0) / 4914) - (tick1 - tick0)}
    if result["synth_tick_max"] >= 2000 or fm_worst >= 3500 or result["missed_ticks"]:
        raise AssertionError(f"{title}: {result}")
    start = cycle0 - tick0 * 4914 - end
    return result | cut(wav, prg.with_name(f"clockwork-{song + 1}-{chip_name}.wav"),
                        start / PAL_HZ, ticks * 4914 / PAL_HZ)


def check_skips(prg: Path, lbl: Path) -> dict[str, object]:
    """SPACE through all movements, the third one left while filter FM is on."""
    v = boot(prg, lbl)
    try:
        for song in (1, 2):
            press_space(v, song, 40, SHOWCASE_TITLES)
        v.until("irq_done", cond=f"@cpu:${zp('FM_ACTIVE'):04x} != $00", timeout=60)
        tick = v.u16(zp("TICK_LO"))
        v.until("irq_done", hits=30, timeout=10)
        if v.u8(0xD011, bank="io") & 0x10 or v.u16(0xFFFA, bank="ram") == v.symbols["nmi_safe"]:
            raise AssertionError("filter FM does not run")
        press_space(v, 3, (v.u8(zp("TICK_LO")) + 20) & 0xFF, SHOWCASE_TITLES)
        if (v.u8(zp("FM_ACTIVE")) or v.u16(0xFFFA, bank="ram") != v.symbols["nmi_safe"]
                or not v.u8(0xD011, bank="io") & 0x10):
            raise AssertionError("SPACE left filter FM on")
        press_space(v, 0, 40, SHOWCASE_TITLES)
    finally:
        v.quit()
    return {"fm_from_tick": tick}


def record_and_analyze(
    prg: Path,
    lbl: Path,
    wav: Path,
    png: Path | None = None,
    chip: int = 1,
    seconds: float = 6.0,
) -> dict[str, object]:
    """Launch headless VICE to record a WAV and analyze volume + spectral centroid."""
    v = boot(prg, lbl, warp=False, sound=str(wav), extra_args=("-sidmodel", str(chip)))
    try:
        v.run(seconds)
    finally:
        v.quit()

    mean_db, max_db = loudness(wav)

    # Per-frame (20 ms = 960 samples @ 48 kHz) centroid & RMS over 1.2 s after boot
    meta = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            "3.5",
            "-t",
            "1.2",
            "-i",
            str(wav),
            "-af",
            (
                "asetnsamples=960,"
                "aspectralstats=measure=centroid,"
                "astats=metadata=1:reset=1:measure_perchannel=RMS_level:measure_overall=none,"
                "ametadata=print:file=-"
            ),
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    centroids = [round(float(m.group(1))) for m in re.finditer(r"centroid=([\d.]+)", meta)]

    if png is not None:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-ss",
                "3.2",
                "-i",
                str(wav),
                "-lavfi",
                "showspectrumpic=s=900x300:legend=0:scale=log:fscale=log:start=30:stop=12000",
                str(png),
            ],
            check=True,
        )

    return {
        "chip": "8580" if chip == 1 else "6581",
        "wav": str(wav),
        "mean_db": mean_db,
        "max_db": max_db,
        "centroid_min": min(centroids) if centroids else None,
        "centroid_max": max(centroids) if centroids else None,
        "centroid_sample": centroids[:16],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path("/tmp/peek_a_sid"))
    ap.add_argument("--seconds", type=float, default=7.0, help="length of the recordings")
    ap.add_argument("--only", nargs="+", metavar="CHECK",
                    help="score attacks timing 8580 6581 proto8580 proto6581 skips 1-8580 ... 4-6581")
    args = ap.parse_args()
    prg, lbl = build(args.out, "TEST")
    proto = build(args.out, "PROTO")
    showcase = build(args.out)

    def record(chip: int) -> dict[str, object]:
        name = "8580" if chip else "6581"
        r = record_and_analyze(prg, lbl, args.out / f"{name}.wav", args.out / f"{name}.png",
                               chip, args.seconds)
        if not (r["mean_db"] > -30 and r["max_db"] < 0 and r["centroid_max"] > r["centroid_min"]):
            raise AssertionError(f"recording {r}")
        return r

    checks = {
        "score": lambda: check_score_in_vice(prg, lbl),
        "attacks": lambda: check_attacks(prg, lbl),
        "timing": lambda: check_timing_and_nmi(prg, lbl),
        "8580": lambda: record(1),
        "6581": lambda: record(0),
        "proto8580": lambda: check_prototypes(*proto, 1),
        "proto6581": lambda: check_prototypes(*proto, 0),
        "skips": lambda: check_skips(*showcase),
    }
    for chip, name in ((1, "8580"), (0, "6581")):
        for song in range(len(SHOWCASE)):
            checks[f"{song + 1}-{name}"] = lambda c=chip, s=song: check_movement(*showcase, c, s)

    if args.only:
        checks = {name: checks[name] for name in args.only}

    launch = Lock()

    def run(name: str) -> tuple[str, bool, object]:
        for attempt in (1, 2):
            with launch:
                time.sleep(4)  # VICE instances share one autostart disk image
            try:
                return name, True, checks[name]()
            except Exception as error:  # report all checks, not only the first failure
                # Rarely the VICE monitor loses one of thousands of replies. Only that is
                # retried: a hanging program fails differently ("not hit within ...").
                if attempt == 1 and str(error).startswith("VICE request"):
                    print(f"retry  {name}: {error}")
                    continue
                return name, False, f"{type(error).__name__}: {error}"
        raise AssertionError("unreachable")

    with ThreadPoolExecutor(min(len(checks), os.cpu_count() or 4)) as pool:
        results = list(pool.map(run, checks))
    for name, ok, detail in results:
        print(f"{'ok    ' if ok else 'FAILED'} {name}: {json.dumps(detail)}")
    raise SystemExit(0 if all(ok for _, ok, _ in results) else 1)


if __name__ == "__main__":
    main()
