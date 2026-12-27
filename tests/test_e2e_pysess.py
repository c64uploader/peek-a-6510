"""End-to-end test driving x64sc following the Peek-a-6510 skill."""

from __future__ import annotations

import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(host: str, port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            try:
                s.connect((host, port))
            except OSError:
                time.sleep(0.05)
            else:
                return
    raise TimeoutError(f"Timed out waiting for {host}:{port}")


def test_e2e_pysess_workflow(tmp_path: Path) -> None:
    x64sc = shutil.which("x64sc")
    cl65 = shutil.which("cl65")
    pysess = shutil.which("pysess")
    if not (x64sc and cl65 and pysess):
        pytest.skip("x64sc, cl65, and pysess are required for e2e test")

    repo_root = Path(__file__).resolve().parent.parent
    skill_root = repo_root / "skills" / "peek-a-6510"
    skill_scripts = skill_root / "scripts"
    hello_s = skill_root / "assets" / "examples" / "hello" / "hello.s"
    prg = tmp_path / "hello.prg"
    lbl = tmp_path / "hello.lbl"
    shot = tmp_path / "hello.png"

    subprocess.run(
        [
            cl65,
            "-t",
            "c64",
            "-C",
            "c64-asm.cfg",
            "-u",
            "__EXEHDR__",
            "-Ln",
            str(lbl),
            "-o",
            str(prg),
            str(hello_s),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    port = _free_port()
    addr = f"127.0.0.1:{port}"
    session = f"vice-e2e-{port}"
    proc = subprocess.Popen(
        [
            x64sc,
            "-console",
            "-default",
            "-sounddev",
            "dummy",
            "-warp",
            "-binarymonitor",
            "-binarymonitoraddress",
            f"ip4://{addr}",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_port("127.0.0.1", port, timeout=10.0)
        time.sleep(0.5)

        def _py(code: str) -> str:
            res = subprocess.run(
                [pysess, "exec", session, "-t", "15", "-c", code],
                check=True,
                capture_output=True,
                text=True,
            )
            return res.stdout

        subprocess.run(
            [
                pysess,
                "new",
                "-n",
                session,
                "-c",
                f"import sys; sys.path.insert(0, {str(skill_scripts)!r}); import vice_driver as vd",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        _py(f"v = vd.Vice({addr!r})")
        _py(f"v.load_symbols({str(lbl)!r}, clear=True)")
        _py("v.bp('loop')")
        _py(f"v.autostart({str(prg)!r}, run=True)")
        stop_out = _py("v.cont(timeout=5)")
        assert "(loop)" in stop_out

        where_out = _py("v.where()")
        assert "PC=" in where_out
        assert "loop" in where_out

        screen_out = _py("v.screen_text()")
        assert "HELLO C64!" in screen_out

        _py(f"v.screenshot({str(shot)!r})")
        assert shot.exists()
        assert shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        _py("v.quit()")
        assert proc.wait(timeout=5.0) == 0
    finally:
        subprocess.run(
            [pysess, "kill", session],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)
