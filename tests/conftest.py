"""Pytest fixtures for launching VICE x64sc with Binary Monitor enabled."""

from __future__ import annotations

import shutil
import socket
import subprocess
import time
from collections.abc import Generator

import pytest
from peek6510.vice import Vice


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
    raise TimeoutError(f"Timed out waiting for {host}:{port} to accept connections")


@pytest.fixture(autouse=True)
def silent(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Transcripts without the lines that need a rendered SID: they take seconds for each song."""
    if request.path.name.startswith("test_music") and request.path.stem not in (
        "test_music_heard",
        "test_music_melody",
        "test_music_part",
    ):
        pytest.importorskip("numpy")
        from peek6510.music.transcript import Transcript

        monkeypatch.setattr(Transcript, "_measured", None)


@pytest.fixture(scope="session")
def vice_proc() -> Generator[tuple[subprocess.Popen[bytes], str]]:
    """Launch one headless x64sc instance per test session."""
    x64sc = shutil.which("x64sc")
    if x64sc is None:
        pytest.skip("x64sc not found on PATH")
    port = _free_port()
    addr = f"127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            x64sc,
            "-default",
            "-console",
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
        time.sleep(0.6)
        yield proc, addr
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)


@pytest.fixture(scope="session")
def vice(vice_proc: tuple[subprocess.Popen[bytes], str]) -> Generator[Vice]:
    """Session-scoped Vice client that verifies clean quit() exit on teardown."""
    proc, addr = vice_proc
    v = Vice(addr, timeout=10.0)
    try:
        yield v
    finally:
        v.quit()
        rc = proc.wait(timeout=5.0)
        assert rc == 0, f"x64sc exited with non-zero status {rc}"
