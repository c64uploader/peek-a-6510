"""Record and analyze a peek-a-sid PRG in VICE (8580 / 6581) via ffmpeg."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

SKILL_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))
import vice_driver as vd  # noqa: E402


def record_and_analyze(
    prg: Path,
    lbl: Path,
    wav: Path,
    png: Path | None = None,
    chip: int = 1,
    seconds: float = 6.0,
    measure_perf: bool = False,
) -> dict[str, object]:
    """Launch headless VICE to record a WAV and analyze volume + spectral centroid."""
    v = vd.Vice.launch(
        headless=True,
        warp=False,
        sound=str(wav),
        extra_args=("-sidmodel", str(chip)),
    )
    try:
        v.load_symbols(str(lbl), clear=True)
        v.autostart(str(prg))
        v.until("main_loop", timeout=20)
        perf = v.perf("synth_tick", count=16, timeout=20) if measure_perf else None
        v.run(seconds)
    finally:
        v.quit()

    vol = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vol)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vol)
    mean_db = float(mean_m.group(1)) if mean_m else None
    max_db = float(max_m.group(1)) if max_m else None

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
        "synth_tick_min": perf.min if perf else None,
        "synth_tick_max": perf.max if perf else None,
        "synth_tick_avg": round(perf.avg, 1) if perf else None,
    }


def check_percussion_wavetables(source: Path) -> None:
    """Reject Noise combined with another waveform in Patch 7's wavetable controls."""
    text = (source / "lab_polymod.inc").read_text()
    tables = ("kick_wt", "bongo_wt", "snare_wt", "hat_wt", "cow_lo_wt", "cow_hi_wt")
    for table in tables:
        match = re.search(rf"^{table}:\n((?:\s+\.byte[^\n]*\n)+)", text, re.MULTILINE)
        if match is None:
            raise RuntimeError(f"missing Patch 7 wavetable: {table}")
        values = [
            int(value, 16)
            for value in re.findall(r"\$([0-9a-fA-F]{2})", match.group(1))
        ]
        for wave in values[::2]:
            if wave & 0x80 and wave & 0x70:
                raise RuntimeError(
                    f"illegal combined Noise control ${wave:02x} in {table}"
                )


def run_lab(
    output: Path,
    seconds: float = 6.0,
    patches: tuple[int, ...] = (1, 2, 3, 4),
) -> bool:
    source = Path(__file__).resolve().parent
    if 7 in patches:
        check_percussion_wavetables(source)
    output.mkdir(parents=True, exist_ok=True)
    passed = True
    summary: list[dict[str, object]] = []
    binaries: dict[str, str] = {}

    for patch in patches:
        prg = output / f"patch{patch}.prg"
        lbl = output / f"patch{patch}.lbl"
        subprocess.run(
            [
                "cl65",
                "-g",
                "-t",
                "c64",
                "-C",
                "c64-asm.cfg",
                "-u",
                "__EXEHDR__",
                "-Wa",
                f"-D,PATCH={patch}",
                "-Ln",
                str(lbl),
                "-o",
                str(prg),
                "peek_a_sid.s",
            ],
            cwd=source,
            check=True,
        )
        binaries[str(prg)] = hashlib.sha256(prg.read_bytes()).hexdigest()

        for chip in (1, 0):
            chip_name = "8580" if chip else "6581"
            result = record_and_analyze(
                prg,
                lbl,
                output / f"patch{patch}-{chip_name}.wav",
                output / f"patch{patch}-{chip_name}.png",
                chip,
                seconds,
                measure_perf=True,
            )
            result["patch"] = patch
            result["centroid_range"] = (
                result["centroid_max"] - result["centroid_min"]
                if result["centroid_max"] is not None and result["centroid_min"] is not None
                else None
            )
            result["passed"] = (
                result["mean_db"] is not None
                and result["mean_db"] > -30.0
                and result["max_db"] is not None
                and result["max_db"] < 0
                and result["synth_tick_max"] is not None
                and result["synth_tick_max"] < 2000
                and result["centroid_range"] is not None
                and result["centroid_range"] > 0
            )
            passed &= bool(result["passed"])
            summary.append(result)
            print(json.dumps(result, sort_keys=True))

    if len(set(binaries.values())) != len(patches):
        raise RuntimeError("PATCH selection failed: selected PRGs do not have distinct hashes")

    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return passed


PAL_HZ = 985248
# VICE's "Joyport I/O simulation" device drives $DC01 with raw, active-low levels.
# Port 1 fire shares bit 4 with SPACE, so it exercises the real CIA1 keyboard path.
SPACE_UP, SPACE_DOWN = 0x1F, 0x0F


def measure_volume(wav: Path, start: float, seconds: float) -> tuple[float, float]:
    """Return (mean dB, max dB) of one section of a WAV."""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
         "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    levels = [re.search(rf"{name}_volume:\s*(-?[\d.]+)\s*dB", log) for name in ("mean", "max")]
    if None in levels:
        raise RuntimeError(f"no volume measured in {wav} at {start:.3f} s")
    return float(levels[0].group(1)), float(levels[1].group(1))


def verify_switcher(output: Path, chip: int = 1) -> bool:
    """Build PATCH=0 and verify every SPACE-driven patch change in headless VICE."""
    source = Path(__file__).resolve().parent
    output.mkdir(parents=True, exist_ok=True)
    prg = output / "peek_a_sid.prg"
    lbl = output / "peek_a_sid.lbl"
    wav = output / f"switcher-{'8580' if chip else '6581'}.wav"
    subprocess.run(
        ["cl65", "-g", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__",
         "-Ln", str(lbl), "-o", str(prg), "peek_a_sid.s"],
        cwd=source,
        check=True,
    )

    expected = (
        "1: MOOG OBERHEIM UNISON",
        "2: ODYSSEY VCS3 S+H",
        "3: NOTCH PHASER PAD",
        "4: 303 ACID 6581 DRIVE",
        "5: PROPHET POLYMOD",
        "6: RINGMOD GLASS BELLS",
        "7: ANALOG DRUM LAB",
    )
    rows: list[dict[str, object]] = []
    v = vd.Vice.launch(
        headless=True,
        warp=False,
        sound=str(wav),
        extra_args=("-sidmodel", str(chip), "-controlport1device", "37"),
    )

    def check_title(index: int, when: str) -> None:
        # Until SPACE_UP is set, the simulated port holds all keys down, SHIFT+C= included,
        # so boot may end up in the lowercase charset.
        lines = str(v.screen_text()).upper().splitlines()
        if expected[index % 7] not in lines[12] or "PRESS SPACE FOR NEXT PATCH" not in lines[13]:
            raise RuntimeError(f"{when}: expected {expected[index % 7]!r}, got {lines[12:14]!r}")

    def press(index: int, phase: int) -> None:
        """Bounce, hold for over a second, release: must advance exactly one patch."""
        v.until("poll_space", cond=f"@cpu:$0020 == ${phase:02x}", timeout=20)
        v.joy(1, SPACE_DOWN)
        v.step_frames(1)
        v.joy(1, SPACE_UP)
        v.step_frames(1)
        v.joy(1, SPACE_DOWN)
        v.step_frames(60)
        check_title(index + 1, "while held")
        v.joy(1, SPACE_UP)
        v.step_frames(10)
        check_title(index + 1, "after release")

    try:
        v.joy(1, SPACE_UP)
        v.load_symbols(str(lbl), clear=True)
        v.autostart(str(prg))
        v.until("main_loop", timeout=20)
        for index in range(8):
            check_title(index, "before measuring")
            begin = v._cpu_cycle()
            # 250 ticks cover at least one note step of every patch.
            tick = v.perf("synth_tick", count=250, timeout=60)
            period = v.perf("irq_200hz", "irq_200hz", count=50, timeout=60)
            rows.append({
                "title": expected[index % 7],
                "start": begin / PAL_HZ,
                "seconds": (v._cpu_cycle() - begin) / PAL_HZ,
                "synth_tick_max": tick.max,
                "irq_period_min": period.min,
                "irq_period_max": period.max,
            })
            if index < 7:
                # Include tick phases just after a TICK_LO wrap (0..19).
                press(index, (100, 5, 200, 10, 18, 0, 30)[index])
        # The driver's KEYBOARD_FEED path must work too.
        v.keys(" ")
        v.step_frames(10)
        check_title(8, "after keys(' ')")
        end = v._cpu_cycle() / PAL_HZ
    finally:
        v.quit()

    # Autostart boots in warp, which is not recorded: align the WAV by its end instead.
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
        capture_output=True,
        text=True,
        check=True,
    )
    offset = float(probe.stdout) - end
    for row in rows:
        row["start"] += offset
        row["mean_db"], row["max_db"] = measure_volume(wav, row["start"], row["seconds"])
        row["passed"] = (
            row["synth_tick_max"] < 2000
            and row["irq_period_max"] < 4914 * 1.5  # a missed IRQ doubles the period
            and row["mean_db"] > -35.0
            and row["max_db"] < 0
        )
        print(json.dumps(row, sort_keys=True))
    passed = all(row["passed"] for row in rows)
    (output / f"{wav.stem}.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"switcher {'8580' if chip else '6581'}: {'passed' if passed else 'FAILED'}")
    return passed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prg", type=Path, nargs="?")
    ap.add_argument("lbl", type=Path, nargs="?")
    ap.add_argument("--wav", type=Path)
    ap.add_argument("--png", type=Path, default=None)
    ap.add_argument("--chip", type=int, default=1, help="0=6581, 1=8580")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument(
        "--lab",
        action="store_true",
        help="build and record all four patches on both chips into --out",
    )
    ap.add_argument(
        "--lab-polymod",
        action="store_true",
        help="build and record Patches 5, 6, and 7 on both chips",
    )
    ap.add_argument(
        "--patches",
        nargs="+",
        type=int,
        choices=range(1, 8),
        help="build and record selected patches on both chips",
    )
    ap.add_argument(
        "--switcher",
        action="store_true",
        help="verify the default PATCH=0 SPACE-bar patch switcher",
    )
    ap.add_argument("--out", type=Path, default=Path("/tmp/peek_a_sid_lab"))
    args = ap.parse_args()

    if args.lab:
        raise SystemExit(0 if run_lab(args.out, args.seconds) else 1)
    if args.lab_polymod:
        raise SystemExit(0 if run_lab(args.out, args.seconds, (5, 6, 7)) else 1)
    if args.patches:
        raise SystemExit(0 if run_lab(args.out, args.seconds, tuple(args.patches)) else 1)
    if args.switcher:
        raise SystemExit(0 if verify_switcher(args.out, args.chip) else 1)
    if args.prg is None or args.lbl is None or args.wav is None:
        ap.error("prg, lbl, and --wav are required unless --lab is used")

    res = record_and_analyze(
        args.prg, args.lbl, args.wav, args.png, args.chip, args.seconds
    )
    for k, val in res.items():
        print(f"{k}: {val}")


if __name__ == "__main__":
    main()
