"""High-level pysess-friendly client for VICE Binary Monitor v2."""

from __future__ import annotations

import atexit
import contextlib
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import weakref
from collections.abc import Callable, Generator, Iterable, Sequence
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self

from .disasm import disasm_bytes, disasm_one
from .hardware import format_cia, format_sid, format_vic
from .perf import Perf, breakdown
from .protocol import (
    CMD_ADVANCE_INSTRUCTIONS,
    CMD_AUTOSTART,
    CMD_BANKS_AVAILABLE,
    CMD_CHECKPOINT_DELETE,
    CMD_CHECKPOINT_LIST,
    CMD_CHECKPOINT_SET,
    CMD_CHECKPOINT_TOGGLE,
    CMD_CONDITION_SET,
    CMD_CPUHISTORY_GET,
    CMD_DISPLAY_GET,
    CMD_DUMP,
    CMD_EXECUTE_UNTIL_RETURN,
    CMD_EXIT,
    CMD_JOYPORT_SET,
    CMD_KEYBOARD_FEED,
    CMD_MEM_GET,
    CMD_MEM_SET,
    CMD_PALETTE_GET,
    CMD_PING,
    CMD_QUIT,
    CMD_REGISTERS_AVAILABLE,
    CMD_REGISTERS_GET,
    CMD_REGISTERS_SET,
    CMD_RESET,
    CMD_RESOURCE_GET,
    CMD_RESOURCE_SET,
    CMD_UNDUMP,
    CMD_VICE_INFO,
    RESP_CHECKPOINT_INFO,
    RESP_JAM,
    RESP_REGISTER_INFO,
    RESP_RESUMED,
    RESP_STOPPED,
    Connection,
    Packet,
    ViceError,
    decode_checkpoint_info,
    decode_register_info,
    iter_sized_items,
)
from .screen import (
    Frame,
    _crop_bounds,
    crop_display,
    decode_screen_ram,
    diff_frames,
    encode_indexed_png,
    format_raster_map,
)
from .symbols import SymbolTable

OP_LOAD = 0x01
OP_STORE = 0x02
OP_EXEC = 0x04
WATCH_OPS: dict[str, int] = {
    "read": OP_LOAD,
    "write": OP_STORE,
    "rw": OP_LOAD | OP_STORE,
}
_CP_KINDS: dict[int, str] = {
    OP_EXEC: "exec",
    OP_LOAD: "read",
    OP_STORE: "write",
    OP_LOAD | OP_STORE: "rw",
}

# Row 0 of the VICE framebuffer shows raster line 1
_FIRST_LINE = 1
# KERNAL loop that waits for a key at the BASIC prompt
_BASIC_IDLE = range(0xE5CD, 0xE5D6)

JOY_UP = 0x01
JOY_DOWN = 0x02
JOY_LEFT = 0x04
JOY_RIGHT = 0x08
JOY_FIRE = 0x10
_JOY_NAMES: dict[str, int] = {
    "up": JOY_UP,
    "down": JOY_DOWN,
    "left": JOY_LEFT,
    "right": JOY_RIGHT,
    "fire": JOY_FIRE,
}


class _Text(str):
    """str subclass whose repr() renders multi-line text cleanly in pysess."""

    def __repr__(self) -> str:
        return str(self)


class _Samples(list[Any]):
    """list subclass whose repr() run-length groups consecutive equal items."""

    def __repr__(self) -> str:
        if not self:
            return "[]"
        runs: list[str] = []
        prev = self[0]
        n = 1
        for item in self[1:]:
            if item == prev:
                n += 1
            else:
                runs.append(f"{n}x {prev!r}" if n > 1 else repr(prev))
                prev = item
                n = 1
        runs.append(f"{n}x {prev!r}" if n > 1 else repr(prev))
        return f"[{', '.join(runs)}]"


class _Breakpoints(list[dict[str, Any]]):
    """list subclass rendering one compact line per breakpoint in repr()."""

    def __repr__(self) -> str:
        if not self:
            return "[]"
        lines: list[str] = []
        for cp in self:
            flags = ["on" if cp.get("enabled", True) else "off"]
            if cp.get("has_cond"):
                flags.append("cond")
            if cp.get("temporary"):
                flags.append("temp")
            flags.append(f"hits={cp.get('hit_count', 0)}")
            lines.append(f"#{cp['id']} {cp['kind']} {cp['addr']} [{', '.join(flags)}]")
        return "\n".join(lines)


class _Regs(dict[str, int]):
    """dict subclass rendering compact hex registers in repr()."""

    def __repr__(self) -> str:
        parts: list[str] = []
        for k, v in self.items():
            if k in ("LIN", "CYC"):
                parts.append(f"{k}={v:03d}")
            elif k == "PC":
                parts.append(f"{k}=${v:04x}")
            else:
                parts.append(f"{k}=${v:02x}")
        return " ".join(parts)


@dataclass
class Stop:
    """Compact summary of a VICE stop/pause event."""

    reason: str
    pc: int
    regs: dict[str, int]
    cp_id: int | None = None
    jammed: bool = False
    exited: bool = False
    sym: str | None = None

    def __repr__(self) -> str:
        if self.exited:
            return "Stop(exited)"
        pc_str = f"${self.pc:04x} ({self.sym})" if self.sym else f"${self.pc:04x}"
        if self.jammed:
            return f"Stop(jammed, pc={pc_str})"
        head = f"{self.reason}={self.cp_id}" if self.cp_id is not None else self.reason
        regs_part = " ".join(
            f"{k}=${self.regs[k]:02x}" for k in ("A", "X", "Y", "SP") if k in self.regs
        )
        suffix = f", {regs_part}" if regs_part else ""
        return f"Stop({head}, pc={pc_str}{suffix})"


def _unlink_quiet(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()


class Snapshot:
    """Reusable temp-file VICE snapshot handle and rollback context manager."""

    def __init__(
        self,
        vice: Vice,
        path: Path,
        cycle: int,
        pc: int,
        lin: int,
        cyc: int,
    ) -> None:
        self._vice_ref = weakref.ref(vice)
        self.path = path
        self.cycle = cycle
        self.pc = pc
        self.lin = lin
        self.cyc = cyc
        self._closed = False
        self._finalizer = weakref.finalize(self, _unlink_quiet, path)

    def __repr__(self) -> str:
        return (
            f"Snapshot(pc=${self.pc:04x}, LIN={self.lin:03d} CYC={self.cyc:03d}, cyc={self.cycle})"
        )

    def restore(self) -> Stop:
        """Restore VICE state from this snapshot, halting first if running."""
        if self._closed or not self._finalizer.alive:
            raise RuntimeError("Snapshot is closed")
        vice = self._vice_ref()
        if vice is None or vice._conn.closed:
            raise RuntimeError("Vice connection is closed")
        with vice._cond:
            is_running = not vice._paused
        if is_running:
            vice.halt()
        vice.load_snapshot(self.path)
        vice._restored_cycle = self.cycle
        return vice._make_stop("snapshot")

    def close(self) -> None:
        """Delete the temp snapshot file and detach it from its Vice client."""
        if self._closed:
            return
        self._closed = True
        self._finalizer()
        vice = self._vice_ref()
        if vice is not None:
            with contextlib.suppress(ValueError):
                vice._snapshots.remove(self)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        try:
            self.restore()
        finally:
            self.close()
        return False


class Vice:
    """Persistent client for VICE's Binary Monitor v2 over TCP."""

    def __init__(self, address: str = "127.0.0.1:6502", timeout: float = 10.0) -> None:
        host, port_str = address.rsplit(":", 1)
        self.host = host.strip("[]")
        self.port = int(port_str)
        self.timeout = timeout

        self._cond = threading.Condition()
        self._paused = False
        self._stop_seq = 0
        self._pc = 0
        self._cached_regs: dict[str, int] = {}
        self._last_cp_id: int | None = None
        self._hit_ids: set[int] = set()  # every checkpoint hit since the last resume
        self._jammed = False
        self._exited = False
        self._cont_fut: Future[Stop] | None = None

        self.vice_version: tuple[int, ...] = ()
        self.banks: dict[str, int] = {}
        self.reg_meta: dict[int, tuple[str, int]] = {}
        self._reg_name_to_id: dict[str, int] = {}
        self.palette: list[tuple[int, int, int]] = []
        self._frame_geom: tuple[int, int] | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._snapshots: list[Snapshot] = []
        self._restored_cycle: int | None = None
        self.symbols = SymbolTable()

        self._conn = Connection(
            self.host,
            self.port,
            timeout=timeout,
            on_event=self._handle_event,
            on_close=self._handle_close,
        )
        try:
            self._sync_initial_state()
        except BaseException:
            self._conn.close()
            raise

    @classmethod
    def launch(
        cls,
        headless: bool = True,
        warp: bool = True,
        port: int = 0,
        extra_args: Sequence[str] = (),
        binary: str = "x64sc",
        timeout: float = 10.0,
        sound: bool | str | os.PathLike[str] = False,
    ) -> Self:
        """Spawn a managed ``x64sc`` instance, wait for Binary Monitor, and connect.

        ``sound=True`` plays audio, ``sound="out.wav"`` records it, and ``sound="out.sidlog"``
        lists all SID register writes for ``peek6510.sound.read_log()``. Files are complete after
        ``quit()``. Playing and WAV need ``warp=False``.
        """
        suffix = "" if isinstance(sound, bool) else os.path.splitext(sound)[1].lower()
        if not isinstance(sound, bool) and suffix not in (".wav", ".sidlog"):
            raise ValueError(f"sound must be a .wav or .sidlog path, not {os.fspath(sound)!r}")
        if sound and warp and suffix != ".sidlog":
            raise ValueError("sound needs warp=False, except for a .sidlog")
        exe = shutil.which(binary)
        if exe is None:
            raise FileNotFoundError(f"VICE binary not found on PATH: {binary!r}")
        if port == 0:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                port = int(probe.getsockname()[1])
        cmd = [exe, "-default"]
        if not sound:
            cmd += ["-sounddev", "dummy"]
        elif sound is not True:
            driver = "dump" if suffix == ".sidlog" else "wav"
            cmd += ["-sounddev", driver, "-soundarg", os.path.abspath(sound)]
        if headless:
            cmd.append("-console")
        if warp:
            cmd.append("-warp")
        cmd += ["-binarymonitor", "-binarymonitoraddress", f"ip4://127.0.0.1:{port}", *extra_args]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + timeout
            while True:
                if proc.poll() is not None:
                    raise RuntimeError(f"{binary} exited early with code {proc.returncode}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"{binary} Binary Monitor did not listen on 127.0.0.1:{port}"
                        ) from None
                    time.sleep(0.05)
            vice = cls(f"127.0.0.1:{port}", timeout=timeout)
            vice._proc = proc
            atexit.register(vice.close)  # do not leave x64sc behind when Python exits
            return vice
        except BaseException:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
            raise

    def _reap_proc(self, timeout: float = 3.0) -> None:
        proc = self._proc
        if proc is None:
            return
        self._proc = None
        atexit.unregister(self.close)
        if proc.poll() is not None:
            return
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        self.close()
        return False

    def close(self) -> None:
        """Close the Binary Monitor socket, quitting and reaping any owned ``x64sc`` process."""
        if self._proc is not None and self._proc.poll() is None and not self._conn.closed:
            with contextlib.suppress(ConnectionError, OSError):
                self._conn.request(CMD_QUIT, cmd_name="QUIT", timeout=2.0)
        self._conn.close()
        for snap in list(getattr(self, "_snapshots", ())):
            snap.close()
        with self._cond:
            self._cond.notify_all()
        self._reap_proc()

    def _sync_initial_state(self) -> None:
        # PING pauses VICE and triggers initial REGISTER_INFO / STOPPED events.
        self._conn.request(CMD_PING, cmd_name="PING")
        with self._cond:
            self._cond.wait_for(lambda: self._paused or self._conn.closed, timeout=self.timeout)
            self._paused = True

        self.vice_version = self._query_vice_info()
        self.banks = self._query_banks()
        self.reg_meta = self._query_registers_available(memspace=0)
        self._reg_name_to_id = {name.lower(): reg_id for reg_id, (name, _) in self.reg_meta.items()}
        self.palette = self._query_palette(use_vic=0)
        self.regs(memspace=0)

    def _handle_close(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def _handle_event(self, pkt: Packet) -> None:
        with self._cond:
            if pkt.resp_type == RESP_REGISTER_INFO:
                with contextlib.suppress(ValueError):
                    raw_regs = decode_register_info(pkt.body)
                    mapped = self._map_regs(raw_regs)
                    self._cached_regs.update(mapped)
                    if "PC" in mapped:
                        self._pc = mapped["PC"]
            elif pkt.resp_type == RESP_STOPPED:
                if len(pkt.body) >= 2:
                    (pc,) = struct.unpack_from("<H", pkt.body, 0)
                    self._pc = pc
                    self._cached_regs["PC"] = pc
                self._paused = True
                self._restored_cycle = None
                self._stop_seq += 1
                self._cond.notify_all()
            elif pkt.resp_type == RESP_RESUMED:
                self._paused = False
                self._jammed = False
                self._restored_cycle = None
                self._last_cp_id = None
                self._hit_ids.clear()
                self._cond.notify_all()
            elif pkt.resp_type == RESP_JAM:
                self._jammed = True
                self._paused = True
                self._stop_seq += 1
                self._cond.notify_all()
            elif pkt.resp_type == RESP_CHECKPOINT_INFO:
                with contextlib.suppress(ValueError):
                    info = decode_checkpoint_info(pkt.body)
                    if info["hit"]:
                        self._last_cp_id = info["id"]
                        self._hit_ids.add(info["id"])

    def _map_regs(self, raw_regs: list[tuple[int, int]]) -> dict[str, int]:
        out: dict[str, int] = {}
        for reg_id, val in raw_regs:
            meta = self.reg_meta.get(reg_id)
            name = meta[0] if meta is not None else f"r{reg_id}"
            out[name] = val
        return out

    def _make_stop(self, fallback_reason: str) -> Stop:
        with self._cond:
            cp_id = self._last_cp_id
            jammed = self._jammed
            exited = self._exited
            pc = self._pc
            regs = dict(self._cached_regs)
        sym = self.symbols.name_for(pc)
        if exited:
            return Stop(reason="exited", pc=pc, regs=regs, exited=True, sym=sym)
        if jammed:
            return Stop(reason="jammed", pc=pc, regs=regs, jammed=True, sym=sym)
        if cp_id is not None:
            return Stop(reason="cp", pc=pc, regs=regs, cp_id=cp_id, sym=sym)
        return Stop(reason=fallback_reason, pc=pc, regs=regs, sym=sym)

    def _check_not_running(self) -> None:
        if self._cont_fut is not None:
            if not self._cont_fut.done():
                raise RuntimeError("target is running (resumed); call v.halt() or v.wait() first")
            fut = self._cont_fut
            self._cont_fut = None
            fut.result()

    def _resolve_bank(self, bank: str | int) -> int:
        if isinstance(bank, int):
            return bank
        key = bank.lower()
        for name, bank_id in self.banks.items():
            if name.lower() == key:
                return bank_id
        raise ValueError(f"Unknown bank {bank!r}; available: {sorted(self.banks)}")

    def _query_vice_info(self) -> tuple[int, ...]:
        pkt, _ = self._conn.request(CMD_VICE_INFO, cmd_name="VICE_INFO")
        body = pkt.body
        if len(body) < 1:
            return ()
        ver_len = body[0]
        if len(body) < 1 + ver_len:
            return ()
        return tuple(body[1 : 1 + ver_len])

    def _query_banks(self) -> dict[str, int]:
        pkt, _ = self._conn.request(CMD_BANKS_AVAILABLE, cmd_name="BANKS_AVAILABLE")
        banks: dict[str, int] = {}
        for item in iter_sized_items(pkt.body):
            (bank_id,) = struct.unpack_from("<H", item, 0)
            name_len = item[2]
            name = item[3 : 3 + name_len].decode("ascii", errors="replace")
            banks[name] = bank_id
        return banks

    def _query_registers_available(self, memspace: int = 0) -> dict[int, tuple[str, int]]:
        pkt, _ = self._conn.request(
            CMD_REGISTERS_AVAILABLE,
            body=struct.pack("<B", memspace),
            cmd_name="REGISTERS_AVAILABLE",
        )
        regs: dict[int, tuple[str, int]] = {}
        for item in iter_sized_items(pkt.body):
            reg_id, bits, name_len = struct.unpack_from("<BBB", item, 0)
            name = item[3 : 3 + name_len].decode("ascii", errors="replace")
            regs[reg_id] = (name, bits)
        return regs

    def _query_palette(self, use_vic: int = 0) -> list[tuple[int, int, int]]:
        pkt, _ = self._conn.request(
            CMD_PALETTE_GET,
            body=struct.pack("<B", use_vic),
            cmd_name="PALETTE_GET",
        )
        return [
            (item[0], item[1], item[2]) for item in iter_sized_items(pkt.body) if len(item) >= 3
        ]

    def _wait_stop_after(
        self,
        seq: int,
        timeout: float | None = None,
    ) -> bool:
        """Wait until _stop_seq advances past seq or the connection closes."""
        with self._cond:
            return self._cond.wait_for(
                lambda: self._stop_seq > seq or self._conn.closed,
                timeout=timeout,
            )

    def _pause_and_sync(self, seq_before: int, timeout: float = 5.0) -> None:
        """Interrupt a running target via PING and wait for STOPPED so the socket stays in sync."""
        with contextlib.suppress(Exception):
            self._conn.request(CMD_PING, timeout=timeout, cmd_name="PING")
        with self._cond:
            self._cond.wait_for(
                lambda: self._stop_seq > seq_before or self._conn.closed,
                timeout=timeout,
            )

    def _step_and_wait(
        self,
        cmd: int,
        body: bytes,
        cmd_name: str,
        reason: str,
        timeout: float | None = None,
    ) -> Stop:
        self._check_not_running()
        with self._cond:
            seq = self._stop_seq
            self._last_cp_id = None
            self._hit_ids.clear()
        self._conn.request(cmd, body=body, timeout=timeout, cmd_name=cmd_name)
        wait_to = self.timeout if timeout is None else timeout
        if not self._wait_stop_after(seq, timeout=wait_to):
            self._pause_and_sync(seq)
            raise TimeoutError(f"{cmd_name} timed out after {wait_to}s (target paused)")
        return self._make_stop(reason)

    def cont(self, timeout: float | None = None) -> Stop:
        """Resume execution until next checkpoint, jam, timeout, or KeyboardInterrupt."""
        self._check_not_running()
        with self._cond:
            seq = self._stop_seq
            self._last_cp_id = None
            self._hit_ids.clear()
        self._conn.request(CMD_EXIT, cmd_name="EXIT")
        try:
            stopped = self._wait_stop_after(seq, timeout=timeout)
        except KeyboardInterrupt:
            self._pause_and_sync(seq)
            raise
        if not stopped:
            self._pause_and_sync(seq)
            stop = self._make_stop("halted")
            where = f"halted at ${stop.pc:04x}"
            if self._at_basic_prompt():
                where += ", BASIC prompt: program crashed, ended, or never started"
            raise TimeoutError(f"cont timed out after {timeout}s ({where})")
        with self._cond:
            disconnected = self._conn.closed and self._stop_seq <= seq
        if disconnected:
            raise ConnectionError("VICE closed connection while running")
        return self._make_stop("halted")

    def _at_basic_prompt(self) -> bool:
        regs = self.regs()
        if regs["PC"] in _BASIC_IDLE:
            return True
        # In the KERNAL interrupt, the address of the waiting loop is near the top of the stack.
        stack = self.mem(0x0100, 0x100)[regs["SP"] + 1 :][:12]
        return any(lo | hi << 8 in _BASIC_IDLE for lo, hi in pairwise(stack))

    def run(self, seconds: float) -> Stop:
        """Resume for up to `seconds`, returning early on stop or halting cleanly."""
        try:
            return self.cont(timeout=seconds)
        except TimeoutError:
            return self._make_stop("halted")

    def resume(self) -> Future[Stop]:
        """Resume execution asynchronously and return a Future[Stop].

        Keeps the pysess session free across turns. Call v.halt() to pause or
        v.wait(timeout=...) to wait for a stop.
        """
        self._check_not_running()
        with self._cond:
            seq = self._stop_seq
            self._last_cp_id = None
            self._hit_ids.clear()
        fut: Future[Stop] = Future()
        fut.set_running_or_notify_cancel()
        self._cont_fut = fut
        try:
            self._conn.request(CMD_EXIT, cmd_name="EXIT")
        except BaseException as exc:
            self._cont_fut = None
            fut.set_exception(exc)
            raise

        def _waiter() -> None:
            try:
                self._wait_stop_after(seq, timeout=None)
                with self._cond:
                    disconnected = self._conn.closed and self._stop_seq <= seq
                if disconnected:
                    raise ConnectionError("VICE closed connection while running")
                fut.set_result(self._make_stop("halted"))
            except BaseException as exc:
                fut.set_exception(exc)

        threading.Thread(target=_waiter, name="vice-resume-waiter", daemon=True).start()
        return fut

    def wait(self, timeout: float | None = None) -> Stop:
        """Wait for a v.resume() run to stop; if timeout expires, halts and raises TimeoutError."""
        if self._cont_fut is None:
            return self._make_stop("paused")
        fut = self._cont_fut
        try:
            stop = fut.result(timeout=timeout)
        except FutureTimeoutError:
            self.halt()
            raise TimeoutError(f"wait timed out after {timeout}s (target halted)") from None
        self._cont_fut = None
        return stop

    def halt(self) -> Stop:
        """Pause a running target (idempotent if already paused)."""
        if self._cont_fut is not None:
            fut = self._cont_fut
            self._cont_fut = None
            if not fut.done():
                with self._cond:
                    seq = self._stop_seq
                self._pause_and_sync(seq)
            return fut.result(timeout=5.0)
        with self._cond:
            paused = self._paused
            seq = self._stop_seq
        if paused:
            return self._make_stop("halted")
        self._pause_and_sync(seq)
        return self._make_stop("halted")

    @contextlib.contextmanager
    def running(self) -> Generator[Future[Stop]]:
        """Keep the target running during the with-block, then halt and join cleanly."""
        fut = self.resume()
        try:
            yield fut
        finally:
            if not fut.done():
                self.halt()
            else:
                self._cont_fut = None
                fut.result()

    @property
    def is_running(self) -> bool:
        """Whether a ``resume()`` is still in progress."""
        return self._cont_fut is not None and not self._cont_fut.done()

    @contextlib.contextmanager
    def fast(self) -> Generator[None]:
        """Run at up to 10x speed without sound inside the with-block (for ``warp=False``).

        Pauses a resumed target first, and resumes it on exit.
        """
        with self.paused():
            if self.resource("SoundDeviceName") in ("wav", "dump"):
                raise RuntimeError("fast() would restart the sound recording")
            saved = {name: self.resource(name) for name in ("Speed", "Sound")}
            try:
                self.set_resource("Sound", 0)
                self.set_resource("Speed", 1000)
                yield
            finally:
                if self.is_running:
                    self.halt()
                for name, value in saved.items():
                    self.set_resource(name, value)

    @contextlib.contextmanager
    def paused(self) -> Generator[None]:
        """Temporarily halt a resumed target, then resume on exit."""
        was_running = self.is_running
        if was_running:
            self.halt()
        try:
            yield
        finally:
            if was_running:
                self.resume()

    def step(self, count: int = 1) -> Stop:
        """Step into `count` instructions."""
        if count < 1 or count > 0xFFFF:
            raise ValueError(f"count must be in 1..65535, got {count}")
        return self._step_and_wait(
            CMD_ADVANCE_INSTRUCTIONS,
            struct.pack("<BH", 0, count),
            "ADVANCE_INSTRUCTIONS(step)",
            "step",
        )

    def next(self, count: int = 1) -> Stop:
        """Step over subroutines for `count` instructions."""
        if count < 1 or count > 0xFFFF:
            raise ValueError(f"count must be in 1..65535, got {count}")
        return self._step_and_wait(
            CMD_ADVANCE_INSTRUCTIONS,
            struct.pack("<BH", 1, count),
            "ADVANCE_INSTRUCTIONS(next)",
            "next",
        )

    def stepout(self, timeout: float | None = None) -> Stop:
        """Execute until returning from the current subroutine."""
        return self._step_and_wait(
            CMD_EXECUTE_UNTIL_RETURN,
            b"",
            "EXECUTE_UNTIL_RETURN",
            "stepout",
            timeout=timeout,
        )

    def reset(self, hard: bool = False) -> Stop:
        """Reset the emulated machine (soft by default, or hard when hard=True)."""
        self._check_not_running()
        with self._cond:
            seq = self._stop_seq
            self._last_cp_id = None
            self._hit_ids.clear()
            self._jammed = False
        reset_type = 1 if hard else 0
        self._conn.request(CMD_RESET, body=struct.pack("<B", reset_type), cmd_name="RESET")
        # VICE may emit a new STOPPED event after processing reset, or remain paused.
        self._wait_stop_after(seq, timeout=0.5)
        self.regs(memspace=0)
        return self._make_stop("reset")

    def autostart(
        self,
        path: str | os.PathLike[str],
        run: bool = True,
        file_index: int = 0,
    ) -> None:
        """Load (and optionally run) a PRG/D64/T64 file via VICE autostart."""
        self._check_not_running()
        encoded = os.fspath(path).encode("utf-8")
        if len(encoded) > 255:
            raise ValueError(f"autostart path too long ({len(encoded)} bytes > 255)")
        with self._cond:
            seq = self._stop_seq
        body = struct.pack("<BHB", 1 if run else 0, file_index, len(encoded)) + encoded
        try:
            self._conn.request(CMD_AUTOSTART, body=body, cmd_name="AUTOSTART")
        except ViceError as exc:
            if not os.path.exists(path):
                raise FileNotFoundError(f"autostart file not found: {os.fspath(path)}") from exc
            raise
        # CMD_AUTOSTART leaves VICE running; re-pause so the next command doesn't trap mid-boot.
        with self._cond:
            resumed = self._cond.wait_for(
                lambda: not self._paused or self._conn.closed,
                timeout=0.5,
            )
        if resumed and not self._conn.closed:
            self._pause_and_sync(seq)

    def load_prg(
        self,
        path: str | os.PathLike[str],
        symbols: str | os.PathLike[str] | None = None,
        run_at: int | str | None = None,
    ) -> int:
        """Load a C64 PRG directly into RAM and return its 16-bit load address."""
        data = Path(path).read_bytes()
        if len(data) < 3:
            raise ValueError(f"PRG file too short ({len(data)} bytes)")
        (load_addr,) = struct.unpack_from("<H", data, 0)
        self.poke(load_addr, data[2:], bank="ram")
        if symbols is not None:
            self.load_symbols(symbols, clear=True)
        if run_at is not None:
            self.set_reg(pc=run_at)
        return load_addr

    def reload(
        self,
        cmd: str | Sequence[str],
        prg: str | os.PathLike[str],
        symbols: str | os.PathLike[str] | None = None,
        run_at: int | str | None = None,
    ) -> int:
        """Build via ``cmd`` and hot-reload ``prg`` on success without touching VICE on failure."""
        res = subprocess.run(
            cmd,
            shell=isinstance(cmd, str),
            check=False,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            raise RuntimeError(f"build failed (rc={res.returncode}): {detail}")
        with self.paused():
            return self.load_prg(prg, symbols=symbols, run_at=run_at)

    def quit(self) -> None:
        """Ask VICE to exit cleanly and close the connection."""
        with contextlib.suppress(ConnectionError, OSError):
            self._conn.request(CMD_QUIT, cmd_name="QUIT", timeout=2.0)
        with self._cond:
            self._exited = True
            self._cond.notify_all()
        self._conn.close()
        self._reap_proc()

    def load_symbols(self, path: str | os.PathLike[str], clear: bool = False) -> int:
        """Load labels from a VICE ``.lbl``/``.vs`` file into ``self.symbols``."""
        if clear:
            self.symbols.clear()
        return self.symbols.load_lbl(path)

    def _set_checkpoint(
        self,
        start: int | str,
        end: int | str | None,
        op: int,
        stop: bool = True,
        cond: str | None = None,
        temp: bool = False,
        memspace: int = 0,
    ) -> dict[str, Any]:
        self._check_not_running()
        start_addr = self.symbols.resolve(start)
        end_addr = start_addr if end is None else self.symbols.resolve(end)
        if start_addr > end_addr:
            raise ValueError(f"start ${start_addr:04x} exceeds end ${end_addr:04x}")
        cond_bytes = cond.encode("utf-8") if cond else None
        if cond_bytes is not None and len(cond_bytes) > 255:
            raise ValueError(f"condition too long ({len(cond_bytes)} bytes > 255)")
        body = struct.pack(
            "<HHBBBBB",
            start_addr,
            end_addr,
            1 if stop else 0,
            1,
            op,
            1 if temp else 0,
            memspace,
        )
        pkt, _ = self._conn.request(
            CMD_CHECKPOINT_SET,
            body=body,
            expected_resp=RESP_CHECKPOINT_INFO,
            cmd_name="CHECKPOINT_SET",
        )
        info = decode_checkpoint_info(pkt.body)
        if cond_bytes is not None:
            cond_body = struct.pack("<IB", info["id"], len(cond_bytes)) + cond_bytes
            try:
                self._conn.request(CMD_CONDITION_SET, body=cond_body, cmd_name="CONDITION_SET")
            except BaseException:
                with contextlib.suppress(Exception):
                    self.clear(info["id"])
                raise
            info["has_cond"] = True
        return info

    def bp(
        self,
        loc: int | str,
        cond: str | None = None,
        temp: bool = False,
        memspace: int = 0,
    ) -> dict[str, Any]:
        """Set an execution breakpoint at an address or symbol name."""
        return self._set_checkpoint(
            loc, None, OP_EXEC, stop=True, cond=cond, temp=temp, memspace=memspace
        )

    def watch(
        self,
        start: int | str,
        end: int | str | None = None,
        wtype: str = "write",
        cond: str | None = None,
        temp: bool = False,
        memspace: int = 0,
    ) -> dict[str, Any]:
        """Set a memory watchpoint (``read``, ``write``, or ``rw``)."""
        op = WATCH_OPS.get(wtype)
        if op is None:
            raise ValueError(f"wtype must be one of {list(WATCH_OPS)}")
        return self._set_checkpoint(
            start, end, op, stop=True, cond=cond, temp=temp, memspace=memspace
        )

    def tracepoint(
        self,
        loc: int | str,
        cond: str | None = None,
        memspace: int = 0,
    ) -> dict[str, Any]:
        """Set a non-stopping execution tracepoint."""
        return self._set_checkpoint(
            loc, None, OP_EXEC, stop=False, cond=cond, temp=False, memspace=memspace
        )

    @contextlib.contextmanager
    def temp_bp(
        self,
        loc: int | str,
        cond: str | None = None,
        memspace: int = 0,
    ) -> Generator[dict[str, Any]]:
        """Set a breakpoint and always delete it on exit."""
        cp = self.bp(loc, cond=cond, temp=False, memspace=memspace)
        try:
            yield cp
        finally:
            with contextlib.suppress(Exception):
                self.clear(cp["id"])

    @contextlib.contextmanager
    def temp_watch(
        self,
        start: int | str,
        end: int | str | None = None,
        wtype: str = "write",
        cond: str | None = None,
        memspace: int = 0,
    ) -> Generator[dict[str, Any]]:
        """Set a watchpoint and always delete it on exit."""
        cp = self.watch(start, end=end, wtype=wtype, cond=cond, temp=False, memspace=memspace)
        try:
            yield cp
        finally:
            with contextlib.suppress(Exception):
                self.clear(cp["id"])

    def _fmt_addr(self, addr: int) -> str:
        sym = self.symbols.name_for(addr)
        return f"${addr:04x} ({sym})" if sym else f"${addr:04x}"

    def bps(self) -> _Breakpoints:
        """List all checkpoints with readable ``addr`` and ``kind`` fields."""
        self._check_not_running()
        _, intermediates = self._conn.request(CMD_CHECKPOINT_LIST, cmd_name="CHECKPOINT_LIST")
        out = _Breakpoints()
        for p in intermediates:
            if p.resp_type != RESP_CHECKPOINT_INFO:
                continue
            info = decode_checkpoint_info(p.body)
            info["kind"] = (
                "trace" if not info["stop"] else _CP_KINDS.get(info["op"], f"0x{info['op']:02x}")
            )
            info["addr"] = (
                self._fmt_addr(info["start"])
                if info["start"] == info["end"]
                else f"{self._fmt_addr(info['start'])}-{self._fmt_addr(info['end'])}"
            )
            out.append(info)
        return out

    def toggle(self, cp_id: int, enabled: bool) -> None:
        """Enable or disable a checkpoint by ID."""
        self._check_not_running()
        body = struct.pack("<IB", cp_id, 1 if enabled else 0)
        self._conn.request(CMD_CHECKPOINT_TOGGLE, body=body, cmd_name="CHECKPOINT_TOGGLE")

    def clear(self, cp_id: int) -> None:
        """Delete a checkpoint by ID."""
        self._check_not_running()
        self._conn.request(
            CMD_CHECKPOINT_DELETE,
            body=struct.pack("<I", cp_id),
            cmd_name="CHECKPOINT_DELETE",
        )

    def clear_all(self) -> None:
        """Delete all checkpoints."""
        for cp in self.bps():
            self.clear(cp["id"])

    def _remaining(self, deadline: float | None) -> float | None:
        return None if deadline is None else deadline - time.monotonic()

    def _hit_raster_cond(self, cond: str, deadline: float | None, desc: str) -> Stop:
        cp = self._set_checkpoint(0x0000, 0xFFFF, OP_EXEC, stop=True, cond=cond, temp=False)
        try:
            remaining = self._remaining(deadline)
            if remaining is not None and remaining <= 0:
                raise TimeoutError(f"{desc} timed out")
            return self._cont_to(cp["id"], remaining, desc)
        finally:
            with contextlib.suppress(Exception):
                self.clear(cp["id"])

    def _hit(self, cp_id: int) -> bool:
        """Return whether checkpoint ``cp_id`` was hit since the last resume."""
        with self._cond:
            return cp_id in self._hit_ids

    def _cont_to(self, cp_id: int, timeout: float | None, desc: str) -> Stop:
        """Resume until checkpoint ``cp_id``; raise if anything else stops the target first."""
        deadline = None if timeout is None else time.monotonic() + timeout
        stop = self.cont(timeout=timeout)
        if stop.reason == "halted":
            # A stepout() cut short by a checkpoint stays armed in VICE and stops once more.
            stop = self.cont(timeout=self._remaining(deadline))
        if stop.jammed or stop.exited or not self._hit(cp_id):
            raise RuntimeError(f"{desc} interrupted by {stop!r}")
        return stop

    def until(
        self,
        loc: int | str,
        cond: str | None = None,
        hits: int = 1,
        timeout: float | None = 5.0,
    ) -> Stop:
        """Run until hitting ``loc`` via a temporary breakpoint (``hits`` times).

        Raises RuntimeError (target stays paused) if another checkpoint or a jam stops it first.
        """
        if hits < 1:
            raise ValueError(f"hits must be >= 1, got {hits}")
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.temp_bp(loc, cond=cond) as cp:
            stop: Stop | None = None
            for i in range(hits):
                remaining = self._remaining(deadline)
                if remaining is not None and remaining <= 0:
                    raise TimeoutError(f"until({loc!r}) timed out after {timeout}s")
                stop = self._cont_to(cp["id"], remaining, f"until({loc!r}) hit {i + 1}/{hits}")
            assert stop is not None
            return stop

    def until_raster(
        self,
        line: int,
        cyc: int | None = None,
        hits: int = 1,
        timeout: float | None = 5.0,
    ) -> Stop:
        """Run until reaching VIC-II rasterline ``line`` (and optional cycle ``cyc``)."""
        if line < 0:
            raise ValueError(f"line must be >= 0, got {line}")
        if cyc is not None and cyc < 0:
            raise ValueError(f"cyc must be >= 0, got {cyc}")
        if hits < 1:
            raise ValueError(f"hits must be >= 1, got {hits}")
        # VICE monitor conditions have no operator precedence; parenthesize both sides.
        cond = f"RL == ${line:x}" if cyc is None else f"(RL == ${line:x}) && (CY >= ${cyc:x})"
        hop_cond = f"RL != ${line:x}"
        deadline = None if timeout is None else time.monotonic() + timeout
        stop: Stop | None = None
        for i in range(hits):
            if i > 0:
                self._hit_raster_cond(hop_cond, deadline, f"until_raster({line})")
            stop = self._hit_raster_cond(cond, deadline, f"until_raster({line})")
        assert stop is not None
        return stop

    def step_frames(self, n: int = 1, timeout: float | None = 5.0) -> Stop:
        """Advance ``n`` full frames from the current rasterline (``LIN``)."""
        if n < 1:
            raise ValueError(f"n must be >= 1, got {n}")
        cur = self.regs()["LIN"]
        deadline = None if timeout is None else time.monotonic() + timeout
        self._hit_raster_cond(f"RL != ${cur:x}", deadline, f"step_frames({n})")
        remaining = self._remaining(deadline)
        return self.until_raster(cur, hits=n, timeout=remaining)

    def collect(
        self,
        loc: int | str | Sequence[int | str],
        fn: Callable[[Self, Stop], Any] | Sequence[str] | None = None,
        count: int = 10,
        cond: str | None = None,
        until: Callable[[Any], Any] | None = None,
        timeout: float | None = 5.0,
        kind: Literal["exec", "read", "write", "rw"] = "exec",
    ) -> _Samples:
        """Hit temporary checkpoint(s) at ``loc`` up to ``count`` times and collect samples."""
        if kind not in ("exec", "read", "write", "rw"):
            raise ValueError(f"kind must be 'exec', 'read', 'write', or 'rw', got {kind!r}")
        if isinstance(loc, (int, str)):
            locs: tuple[int | str, ...] = (loc,)
        else:
            locs = tuple(loc)
            if not locs:
                raise ValueError("loc must not be empty")
        if fn is None:

            def sampler(_v: Self, s: Stop) -> Any:
                return dict(s.regs)

        elif callable(fn):
            sampler = fn
        elif isinstance(fn, Sequence) and not isinstance(fn, (str, bytes)):
            fields = tuple(fn)

            def sampler(v: Self, s: Stop) -> tuple[Any, ...]:
                regs_ci = {k.lower(): val for k, val in s.regs.items()}
                out: list[Any] = []
                for name in fields:
                    key = name.lower()
                    if key == "sym":
                        out.append(s.sym or f"${s.pc:04x}")
                    elif key in regs_ci:
                        out.append(regs_ci[key])
                    else:
                        out.append(v.u8(name))
                return tuple(out)

        else:
            raise TypeError(f"fn must be callable, sequence of field names, or None, got {fn!r}")
        rows = _Samples()
        deadline = None if timeout is None else time.monotonic() + timeout
        cp_ids: set[int] = set()
        try:
            for target in locs:
                if kind == "exec":
                    cp = self.bp(target, cond=cond)
                else:
                    cp = self.watch(target, wtype=kind, cond=cond)
                cp_ids.add(cp["id"])
            for _ in range(count):
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    if rows:
                        return rows
                    raise TimeoutError(f"collect timed out after {timeout}s with 0 hits")
                try:
                    stop = self.cont(timeout=remaining)
                except TimeoutError:
                    if rows:
                        return rows
                    raise
                if stop.cp_id not in cp_ids:
                    break
                row = sampler(self, stop)
                rows.append(row)
                if until is not None and until(row):
                    break
        finally:
            for cp_id in cp_ids:
                with contextlib.suppress(Exception):
                    self.clear(cp_id)
        return rows

    @staticmethod
    def _fmt_locs(locs: Iterable[int | str]) -> str:
        names = [f"${x:04x}" if isinstance(x, int) else x for x in locs]
        if len(names) > 4:
            return f"{names[0]}..{names[-1]} ({len(names)} locations)"
        return ", ".join(names)

    def always(
        self,
        loc: int | str | Sequence[int | str],
        cond: str,
        frames: int = 50,
        timeout: float = 60.0,
    ) -> _Text:
        """Assert that ``cond`` holds every time ``loc`` executes, for at least ``frames`` frames.

        Runs at full speed. Raises AssertionError at the first violation (target stays paused
        there), or if any ``loc`` is not reached within ``frames`` frames.
        """
        if frames < 1:
            raise ValueError(f"frames must be >= 1, got {frames}")
        locs = [loc] if isinstance(loc, (int, str)) else list(loc)
        if not locs:
            raise ValueError("loc must not be empty")
        _, frame_cycles = self._timing_geom()
        deadline = time.monotonic() + timeout
        with contextlib.ExitStack() as stack:
            # VICE conditions have no NOT operator.
            bad = {
                stack.enter_context(self.temp_bp(x, cond=f"({cond}) == $00"))["id"]: x for x in locs
            }
            unseen = {stack.enter_context(self.temp_bp(x))["id"]: x for x in locs}
            begin = self._cpu_cycle()
            while (elapsed := self._cpu_cycle() - begin) < frames * frame_cycles:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"always timed out after {timeout}s "
                        f"({elapsed / frame_cycles:.0f}/{frames} frames)"
                    )
                stop = self.run(min(remaining, 0.1))
                for cp_id, name in bad.items():
                    if self._hit(cp_id):
                        n = (self._cpu_cycle() - begin) / frame_cycles
                        raise AssertionError(
                            f"{self._fmt_locs([name])}: {cond} violated after {n:.1f} frames\n"
                            f"{self.where()}"
                        )
                seen = [cp_id for cp_id in unseen if self._hit(cp_id)]
                for cp_id in seen:
                    del unseen[cp_id]
                    self.clear(cp_id)
                    begin = self._cpu_cycle()
                if stop.jammed or stop.exited or (stop.cp_id is not None and not seen):
                    raise RuntimeError(f"always interrupted by {stop!r}")
            if unseen:
                names = self._fmt_locs(unseen.values())
                raise AssertionError(f"{names} not reached in {frames} frames")
        return _Text(f"{self._fmt_locs(locs)}: {cond} held for {elapsed // frame_cycles} frames")

    def perf(
        self,
        start: int | str,
        end: int | str | None = None,
        count: int = 1,
        top: int = 0,
        timeout: float | None = 10.0,
    ) -> Perf:
        """Measure exact cycles from ``start`` to ``end`` (default: its RTS), ``count`` times.

        ``top=N`` adds the N most expensive routines of the slowest run. Interrupts taken
        during a run count toward its total and show up there as ``[irq]``.
        """
        if count < 1:
            raise ValueError(f"count must be >= 1, got {count}")
        if top < 0:
            raise ValueError(f"top must be >= 0, got {top}")
        start_addr = self.symbols.resolve(start)
        same = end is not None and self.symbols.resolve(end) == start_addr
        line_cycles, frame_cycles = self._timing_geom()
        deadline = None if timeout is None else time.monotonic() + timeout
        label = f"{start}..{'rts' if end is None else end}"
        cycles: list[int] = []
        rows: dict[str, int] = {}
        span = ""
        stop = self.until(start, timeout=timeout)
        for i in range(count):
            if i and not same:
                stop = self.until(start, timeout=self._remaining(deadline))
            begin, clock = stop, self._cpu_cycle()
            if end is None:
                stop = self.stepout(timeout=self._remaining(deadline))
                if stop.regs["SP"] != (begin.regs["SP"] + 2) & 0xFF:
                    raise RuntimeError(
                        f"perf({start!r}) did not reach its RTS ({stop!r}); pass end="
                    )
            else:
                stop = self.until(end, timeout=self._remaining(deadline))
            # History clocks are off by the instruction in progress; the raster position is
            # exact but wraps every frame. Together they give the exact count.
            rough = self._cpu_cycle() - clock
            a, b = begin.regs, stop.regs
            part = (b["LIN"] - a["LIN"]) * line_cycles + b["CYC"] - a["CYC"]
            took = part + round((rough - part) / frame_cycles) * frame_cycles
            if not cycles or took > max(cycles):
                span = f"L{a['LIN']}:{a['CYC']}->L{b['LIN']}:{b['CYC']}"
                if top:
                    history = self._read_history(min(took // 2 + 16, 0xFFFF))
                    rows = breakdown(history, start_addr, took, self.symbols)
            cycles.append(took)
        return Perf(label, tuple(cycles), span, line_cycles, frame_cycles, rows, top)

    def _mem_header(
        self,
        addr: int | str,
        length: int,
        bank: str | int,
        memspace: int,
        sidefx: bool,
    ) -> bytes:
        addr_int = self.symbols.resolve(addr)
        if length <= 0:
            raise ValueError(f"length must be positive, got {length}")
        end = addr_int + length - 1
        if end > 0xFFFF:
            raise ValueError(f"range ${addr_int:04x}-${end:04x} exceeds $ffff")
        bank_id = self._resolve_bank(bank)
        return struct.pack("<BHHBH", 1 if sidefx else 0, addr_int, end, memspace, bank_id)

    def mem(
        self,
        addr: int | str,
        length: int,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> bytes:
        """Read `length` bytes starting at `addr` (sidefx=False by default)."""
        self._check_not_running()
        body = self._mem_header(addr, length, bank, memspace, sidefx)
        pkt, _ = self._conn.request(CMD_MEM_GET, body=body, cmd_name="MEM_GET")
        if len(pkt.body) < 2:
            raise ValueError("MEM_GET response too short")
        (resp_len,) = struct.unpack_from("<H", pkt.body, 0)
        if resp_len == 0 and length == 0x10000:
            # VICE wraps the uint16 response length to 0 for a full 64 KiB MEM_GET.
            return pkt.body[2 : 2 + length]
        return pkt.body[2 : 2 + resp_len]

    def poke(
        self,
        addr: int | str,
        data: int | bytes | bytearray | Iterable[int],
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> None:
        """Write bytes (or a single 0..255 int) starting at `addr`."""
        self._check_not_running()
        if isinstance(data, int):
            if not 0 <= data <= 0xFF:
                raise ValueError(f"byte value out of range: {data}")
            payload = bytes([data])
        else:
            payload = bytes(data)
        header = self._mem_header(addr, len(payload), bank, memspace, sidefx)
        self._conn.request(CMD_MEM_SET, body=header + payload, cmd_name="MEM_SET")

    def u8(
        self,
        addr: int | str,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> int:
        """Read a single unsigned byte from `addr`."""
        return self.mem(addr, 1, bank=bank, memspace=memspace, sidefx=sidefx)[0]

    def u16(
        self,
        addr: int | str,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> int:
        """Read a little-endian 16-bit word from `addr`."""
        raw = self.mem(addr, 2, bank=bank, memspace=memspace, sidefx=sidefx)
        return raw[0] | (raw[1] << 8)

    def hexdump(
        self,
        addr: int | str,
        length: int = 64,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> _Text:
        """Return a formatted hex + ASCII dump of memory."""
        base = self.symbols.resolve(addr)
        data = self.mem(base, length, bank=bank, memspace=memspace, sidefx=sidefx)
        lines: list[str] = []
        for offset in range(0, len(data), 16):
            chunk = data[offset : offset + 16]
            hex_part = " ".join(f"{b:02x}" for b in chunk)
            ascii_part = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
            lines.append(f"${base + offset:04x}: {hex_part:<47}  {ascii_part}")
        return _Text("\n".join(lines))

    def find(
        self,
        pattern: bytes | bytearray | Iterable[int],
        start: int | str = 0,
        end: int | str = 0xFFFF,
        bank: str | int = "cpu",
        memspace: int = 0,
    ) -> list[int]:
        """Search memory range ``start..end`` for ``pattern`` and return matching addresses."""
        needle = bytes(pattern)
        if not needle:
            raise ValueError("pattern must not be empty")
        start_addr = self.symbols.resolve(start)
        end_addr = self.symbols.resolve(end)
        if start_addr > end_addr:
            raise ValueError(f"start ${start_addr:04x} exceeds end ${end_addr:04x}")
        data = self.mem(start_addr, end_addr - start_addr + 1, bank=bank, memspace=memspace)
        hits: list[int] = []
        pos = data.find(needle, 0)
        while pos != -1:
            hits.append(start_addr + pos)
            pos = data.find(needle, pos + 1)
        return hits

    def disasm(
        self,
        addr: int | str | None = None,
        count: int = 12,
        bank: str | int = "cpu",
        memspace: int = 0,
        cycles: bool = False,
    ) -> _Text:
        """Disassemble `count` 6502/6510 instructions starting at `addr` (default: PC)."""
        r = self.regs(memspace=memspace)
        pc = r.get("PC", self._pc)
        start = pc if addr is None else self.symbols.resolve(addr)
        length = min(max(count * 3, 1), 0x10000 - start)
        data = self.mem(start, length, bank=bank, memspace=memspace)
        lines = disasm_bytes(
            data, start, count, symbols=self.symbols, highlight_pc=pc, cycles=cycles
        )
        return _Text("\n".join(lines))

    def where(self, disasm_lines: int = 6, bank: str | int = "cpu") -> _Text:
        """One-shot summary of CPU state, flags, banking, raster position, and disassembly."""
        r = self.regs(memspace=0)
        pc = r.get("PC", self._pc)
        sym = self.symbols.name_for(pc)
        pc_label = f"${pc:04x} ({sym})" if sym else f"${pc:04x}"
        fl = r.get("FL", 0)
        flags = "".join(
            ch if (fl & (1 << bit)) else "."
            for bit, ch in (
                (7, "N"),
                (6, "V"),
                (5, "-"),
                (4, "B"),
                (3, "D"),
                (2, "I"),
                (1, "Z"),
                (0, "C"),
            )
        )
        header = (
            f"PC={pc_label}  A={r.get('A', 0):02x} X={r.get('X', 0):02x} "
            f"Y={r.get('Y', 0):02x} SP={r.get('SP', 0):02x}  "
            f"FL={fl:02x} [{flags}]  "
            f"00={r.get('00', 0):02x} 01={r.get('01', 0):02x}  "
            f"LIN={r.get('LIN', 0):03d} CYC={r.get('CYC', 0):03d}"
        )
        length = min(max(disasm_lines * 3, 1), 0x10000 - pc)
        data = self.mem(pc, length, bank=bank, memspace=0)
        lines = disasm_bytes(data, pc, disasm_lines, symbols=self.symbols, highlight_pc=pc)
        return _Text("\n".join([header, *lines]))

    def screen_text(self) -> _Text:
        """Decode the active 40x25 C64 text screen respecting $DD00 bank and $D018 base."""
        dd00 = self.u8(0xDD00, bank="io", sidefx=False)
        d018 = self.u8(0xD018, bank="io", sidefx=False)
        bank_base = (3 - (dd00 & 0x03)) * 0x4000
        screen_addr = bank_base + ((d018 >> 4) & 0x0F) * 0x0400
        lowercase = bool((d018 >> 1) & 0x01)
        raw = self.mem(screen_addr, 1000, bank="ram", sidefx=False)
        return _Text(decode_screen_ram(raw, lowercase=lowercase))

    def _display_raw(self) -> tuple[bytes, int, int, int, int, int, int]:
        self._check_not_running()
        pkt, _ = self._conn.request(CMD_DISPLAY_GET, body=b"\x00\x00", cmd_name="DISPLAY_GET")
        body = pkt.body
        if len(body) < 17:
            raise ValueError(f"DISPLAY_GET response too short: {len(body)} bytes")
        info_len, dw, dh, xo, yo, iw, ih, _bpp = struct.unpack_from("<IHHHHHHB", body, 0)
        buf_offset = 4 + info_len
        (buf_len,) = struct.unpack_from("<I", body, buf_offset)
        pixels = body[buf_offset + 4 : buf_offset + 4 + buf_len]
        if len(pixels) < dw * dh:
            # VICE 3.10 DISPLAY_GET can omit the last few border bytes.
            pixels += b"\x00" * (dw * dh - len(pixels))
        # VICE reports the screen as starting at raster line 51 (its first line), not at its row.
        return pixels, dw, dh, xo, yo - _FIRST_LINE, iw, ih

    def frame(
        self,
        crop: Literal["visible", "inner", "full"] = "visible",
    ) -> Frame:
        """Return a ``Frame`` of palette indices (0..15) with crop origin ``(x0, y0)``."""
        pixels, dw, dh, xo, yo, iw, ih = self._display_raw()
        x0, y0, _x1, _y1 = _crop_bounds(dw, dh, xo, yo, iw, ih, crop=crop)
        cropped, width, height = crop_display(pixels, dw, dh, xo, yo, iw, ih, crop=crop)
        return Frame(cropped, width, height, x0=x0, y0=y0 + _FIRST_LINE)

    def raster_map(self, margin: int = 32, lines: tuple[int, int] | None = None) -> _Text:
        """Compress visible scanlines into run-length color bands keyed by VIC raster line."""
        pixels, dw, dh, xo, yo, iw, ih = self._display_raw()
        return _Text(
            format_raster_map(
                pixels, dw, dh, xo, yo, iw, ih, margin=margin, lines=lines, first_line=_FIRST_LINE
            )
        )

    def frame_diff(
        self,
        prev: Frame | tuple[bytes, int, int],
        crop: Literal["visible", "inner", "full"] = "visible",
    ) -> _Text:
        """Diff current display against a previous ``v.frame()`` result."""
        if isinstance(prev, Frame):
            before, bw, bh = prev.pixels, prev.width, prev.height
        else:
            before, bw, bh = prev
        cur = self.frame(crop=crop)
        if (bw, bh) != (cur.width, cur.height):
            raise ValueError(
                f"Frame size mismatch: prev {(bw, bh)} vs current {(cur.width, cur.height)}"
            )
        return _Text(diff_frames(before, cur.pixels, cur.width, cur.height))

    def screenshot(
        self,
        path: str | os.PathLike[str],
        crop: Literal["visible", "inner", "full"] = "visible",
    ) -> Path:
        """Capture the current VICE display as an 8-bit indexed PNG file."""
        cur = self.frame(crop=crop)
        out = Path(path)
        out.write_bytes(encode_indexed_png(cur.pixels, cur.width, cur.height, self.palette))
        return out

    def vic(self) -> _Text:
        """Read and format VIC-II registers without side effects."""
        vic_regs = self.mem(0xD000, 0x2F, bank="io", sidefx=False)
        dd00 = self.u8(0xDD00, bank="io", sidefx=False)
        return _Text(format_vic(vic_regs, dd00))

    def sid(self) -> _Text:
        """Read and format SID registers without side effects."""
        return _Text(format_sid(self.mem(0xD400, 0x19, bank="io", sidefx=False)))

    def cia(self) -> _Text:
        """Read and format CIA1/CIA2 registers without acknowledging interrupts."""
        cia1 = self.mem(0xDC00, 0x10, bank="io", sidefx=False)
        cia2 = self.mem(0xDD00, 0x10, bank="io", sidefx=False)
        return _Text(format_cia(cia1, cia2))

    def keys(self, text: str | bytes) -> None:
        """Queue keyboard input via KEYBOARD_FEED (0x72)."""
        self._check_not_running()
        if isinstance(text, str):
            payload = text.replace("\n", "\r").upper().encode("ascii")
        else:
            payload = text
        if not 1 <= len(payload) <= 255:
            raise ValueError(f"keys payload length must be 1..255, got {len(payload)}")
        body = struct.pack("<B", len(payload)) + payload
        self._conn.request(CMD_KEYBOARD_FEED, body=body, cmd_name="KEYBOARD_FEED")

    def joy(self, port: int, *inputs: int | str) -> None:
        """Set C64 joystick port 1 or 2 via direction names or bitmasks (empty = release)."""
        self._check_not_running()
        if port not in (1, 2):
            raise ValueError(f"port must be 1 or 2, got {port}")
        value = 0
        for item in inputs:
            if isinstance(item, int):
                value |= item
            else:
                bit = _JOY_NAMES.get(item.lower())
                if bit is None:
                    raise ValueError(
                        f"Unknown joystick input {item!r}; expected one of {list(_JOY_NAMES)}"
                    )
                value |= bit
        if not 0 <= value <= 0xFF:
            raise ValueError(f"value must be 0..255, got {value}")
        body = struct.pack("<HH", port - 1, value)
        self._conn.request(CMD_JOYPORT_SET, body=body, cmd_name="JOYPORT_SET")

    def save_snapshot(
        self,
        path: str | os.PathLike[str],
        roms: bool = False,
        disks: bool = False,
    ) -> None:
        """Write a VICE snapshot file via DUMP (0x41)."""
        self._check_not_running()
        encoded = os.fspath(path).encode("utf-8")
        if len(encoded) > 255:
            raise ValueError(f"snapshot path too long ({len(encoded)} bytes > 255)")
        body = struct.pack("<BBB", 1 if roms else 0, 1 if disks else 0, len(encoded)) + encoded
        self._conn.request(CMD_DUMP, body=body, cmd_name="DUMP")

    def load_snapshot(self, path: str | os.PathLike[str]) -> int:
        """Load a VICE snapshot file via UNDUMP (0x42), returning the new PC."""
        self._check_not_running()
        encoded = os.fspath(path).encode("utf-8")
        if len(encoded) > 255:
            raise ValueError(f"snapshot path too long ({len(encoded)} bytes > 255)")
        body = struct.pack("<B", len(encoded)) + encoded
        pkt, _ = self._conn.request(CMD_UNDUMP, body=body, cmd_name="UNDUMP")
        if len(pkt.body) < 2:
            raise ValueError("UNDUMP response too short")
        (pc,) = struct.unpack_from("<H", pkt.body, 0)
        with self._cond:
            self._pc = pc
            self._cached_regs["PC"] = pc
            self._jammed = False
            self._restored_cycle = None
        self.regs(memspace=0)
        return pc

    def snapshot(self) -> Snapshot:
        """Capture current state to a temp ``.vsf`` handle / rollback context manager."""
        self._check_not_running()
        fd, raw_path = tempfile.mkstemp(prefix="vice_snap_", suffix=".vsf")
        os.close(fd)
        path = Path(raw_path)
        try:
            self.save_snapshot(path)
        except BaseException:
            _unlink_quiet(path)
            raise
        regs = self.regs(memspace=0)
        cycle = self._restored_cycle if self._restored_cycle is not None else self._cpu_cycle()
        snap = Snapshot(
            self,
            path,
            cycle=cycle,
            pc=regs.get("PC", 0),
            lin=regs.get("LIN", 0),
            cyc=regs.get("CYC", 0),
        )
        self._snapshots.append(snap)
        if len(self._snapshots) > 16:
            del self._snapshots[:-16]
        return snap

    def step_back(self, count: int = 1, snapshot: Snapshot | None = None) -> Stop:
        """Reverse-step ``count`` instructions via snapshot restore + deterministic replay."""
        self._check_not_running()
        if count < 1:
            raise ValueError(f"count must be >= 1, got {count}")
        # VICE returns history oldest->newest and does not clear it on UNDUMP;
        # walk backwards keeping strictly decreasing cycles to follow the active timeline.
        entries = self._read_history(max(count * 4, 256))
        chain: list[int] = []
        for _regs, cyc, _instr in reversed(entries):
            if not chain or cyc < chain[-1]:
                chain.append(cyc)
                if len(chain) > count:
                    break
        if len(chain) <= count:
            raise RuntimeError(
                f"Cannot step back {count} instructions: only {max(0, len(chain) - 1)} in history"
            )
        target_cyc = chain[count]
        if snapshot is not None:
            if snapshot.cycle > target_cyc:
                raise RuntimeError(
                    f"Snapshot cycle {snapshot.cycle} is after target cycle {target_cyc}"
                )
            snap = snapshot
        else:
            candidates = [s for s in self._snapshots if not s._closed and s.cycle <= target_cyc]
            if not candidates:
                raise RuntimeError(
                    f"No snapshot predates target cycle {target_cyc}; call v.snapshot() first"
                )
            snap = max(candidates, key=lambda s: s.cycle)
        snap.restore()
        cur_cyc = snap.cycle
        while cur_cyc < target_cyc:
            delta = target_cyc - cur_cyc
            k = max(1, delta // 64) if delta > 128 else 1
            self.step(k)
            cur_cyc = self._cpu_cycle()
        if cur_cyc != target_cyc:
            raise RuntimeError(f"Replay overshot target cycle {target_cyc} (landed at {cur_cyc})")
        return self._make_stop("step_back")

    def bisect(
        self,
        bad_fn: Callable[[Self], Any],
        frames: int = 60,
        timeout: float | None = 10.0,
    ) -> tuple[int, Snapshot] | None:
        """Binary-search up to ``frames`` frames for the first frame where ``bad_fn(self)`` holds.

        Returns ``(first_bad_frame, snapshot_at_prev_frame)`` or ``None`` if still good.
        """
        self._check_not_running()
        if frames < 1:
            raise ValueError(f"frames must be >= 1, got {frames}")
        deadline = None if timeout is None else time.monotonic() + timeout
        s_lo = self.snapshot()
        if bad_fn(self):
            return 0, s_lo
        self.step_frames(frames, timeout=self._remaining(deadline))
        if not bad_fn(self):
            s_lo.restore()
            s_lo.close()
            return None
        lo, hi = 0, frames
        while hi - lo > 1:
            mid = (lo + hi) // 2
            s_lo.restore()
            self.step_frames(mid - lo, timeout=self._remaining(deadline))
            if bad_fn(self):
                hi = mid
            else:
                new_lo = self.snapshot()
                s_lo.close()
                s_lo = new_lo
                lo = mid
        s_lo.restore()
        self.step_frames(1, timeout=self._remaining(deadline))
        return hi, s_lo

    def resource(self, name: str) -> str | int:
        """Read a VICE resource value (string or signed int)."""
        self._check_not_running()
        encoded = name.encode("utf-8")
        if not 1 <= len(encoded) <= 255:
            raise ValueError(f"resource name length must be 1..255, got {len(encoded)}")
        pkt, _ = self._conn.request(
            CMD_RESOURCE_GET,
            body=struct.pack("<B", len(encoded)) + encoded,
            cmd_name="RESOURCE_GET",
        )
        body = pkt.body
        if len(body) < 2:
            raise ValueError("RESOURCE_GET response too short")
        res_type, val_len = body[0], body[1]
        raw_val = body[2 : 2 + val_len]
        if res_type == 0:
            return raw_val.decode("utf-8", errors="replace")
        if res_type == 1:
            if val_len == 4:
                return int(struct.unpack("<i", raw_val)[0])
            return int.from_bytes(raw_val, "little", signed=True)
        raise ValueError(f"Unknown resource type {res_type}")

    def set_resource(self, name: str, value: str | int) -> None:
        """Set a VICE resource value (string or int)."""
        self._check_not_running()
        name_bytes = name.encode("utf-8")
        if not 1 <= len(name_bytes) <= 255:
            raise ValueError(f"resource name length must be 1..255, got {len(name_bytes)}")
        if isinstance(value, str):
            res_type = 0
            val_bytes = value.encode("utf-8")
        else:
            res_type = 1
            val_bytes = struct.pack("<i", value)
        if not 1 <= len(val_bytes) <= 255:
            raise ValueError(f"resource value length must be 1..255, got {len(val_bytes)}")
        body = (
            struct.pack("<BB", res_type, len(name_bytes))
            + name_bytes
            + struct.pack("<B", len(val_bytes))
            + val_bytes
        )
        self._conn.request(CMD_RESOURCE_SET, body=body, cmd_name="RESOURCE_SET")

    def regs(self, memspace: int = 0) -> _Regs:
        """Read CPU registers for `memspace` (default 0 = main 6510 CPU)."""
        self._check_not_running()
        pkt, _ = self._conn.request(
            CMD_REGISTERS_GET,
            body=struct.pack("<B", memspace),
            cmd_name="REGISTERS_GET",
        )
        mapped = _Regs(self._map_regs(decode_register_info(pkt.body)))
        if memspace == 0:
            with self._cond:
                self._cached_regs.update(mapped)
                if "PC" in mapped:
                    self._pc = mapped["PC"]
        return mapped

    def set_reg(self, memspace: int = 0, **values: int | str) -> _Regs:
        """Set one or more CPU registers by case-insensitive name (``pc`` accepts symbols)."""
        self._check_not_running()
        if not values:
            return self.regs(memspace=memspace)
        items = bytearray()
        for name, val in values.items():
            reg_id = self._reg_name_to_id.get(name.lower())
            if reg_id is None:
                available = sorted(n for n, _ in self.reg_meta.values())
                raise ValueError(f"Unknown register {name!r}; available: {available}")
            if isinstance(val, str):
                if name.lower() != "pc":
                    raise TypeError(f"Register {name!r} requires an int, got {val!r}")
                val = self.symbols.resolve(val)
            items += struct.pack("<BBH", 3, reg_id, val & 0xFFFF)
        body = struct.pack("<BH", memspace, len(values)) + bytes(items)
        pkt, _ = self._conn.request(
            CMD_REGISTERS_SET,
            body=body,
            expected_resp=RESP_REGISTER_INFO,
            cmd_name="REGISTERS_SET",
        )
        mapped = _Regs(self._map_regs(decode_register_info(pkt.body)))
        if memspace == 0:
            with self._cond:
                self._cached_regs.update(mapped)
                if "PC" in mapped:
                    self._pc = mapped["PC"]
        return mapped

    def _read_history(
        self,
        count: int,
        memspace: int = 0,
    ) -> list[tuple[dict[str, int], int, bytes]]:
        self._check_not_running()
        if count < 1:
            raise ValueError(f"count must be >= 1, got {count}")
        body = struct.pack("<BI", memspace, count)
        pkt, _ = self._conn.request(CMD_CPUHISTORY_GET, body=body, cmd_name="CPUHISTORY_GET")
        buf = pkt.body
        if len(buf) < 4:
            return []
        (entry_count,) = struct.unpack_from("<I", buf, 0)
        pos = 4
        entries: list[tuple[dict[str, int], int, bytes]] = []
        for _ in range(entry_count):
            if pos >= len(buf):
                break
            item_size = buf[pos]
            pos += 1
            item_end = pos + item_size
            if item_end > len(buf):
                break
            raw_regs: list[tuple[int, int]] = []
            rpos = pos
            for r_item in iter_sized_items(buf, pos):
                reg_id = r_item[0]
                (reg_val,) = struct.unpack_from("<H", r_item, 1)
                raw_regs.append((reg_id, reg_val))
                rpos += 1 + len(r_item)
            rpos += 2  # u16 register count
            (cycle,) = struct.unpack_from("<Q", buf, rpos)
            rpos += 8
            instr_len = buf[rpos]
            rpos += 1
            instr = buf[rpos : rpos + instr_len]
            entries.append((self._map_regs(raw_regs), cycle, instr))
            pos = item_end
        return entries

    def cycle(self) -> int:
        """CPU cycles since power-on, for example to cut a part out of a ``.sidlog``."""
        return self._cpu_cycle()

    def _cpu_cycle(self, memspace: int = 0) -> int:
        entries = self._read_history(1, memspace=memspace)
        return entries[0][1] if entries else 0

    def _timing_geom(self) -> tuple[int, int]:
        if self._frame_geom is None:
            _, dw, dh, *_ = self._display_raw()
            cpl = dw // 8
            self._frame_geom = (cpl, dh * cpl)
        return self._frame_geom

    def trace(self, count: int = 10, step_over: bool = False, collapse: bool = True) -> _Text:
        """Step `count` instructions with exact cycle deltas (+dCYC) and changed registers."""
        if count < 1:
            raise ValueError(f"count must be >= 1, got {count}")
        cpl, frame_cycles = self._timing_geom()
        prev_regs = self.regs()
        prev_cyc = self._cpu_cycle() if step_over else 0
        lines: list[str] = []
        run: tuple[int, int, int, int, str, int, int] | None = None

        def _flush() -> None:
            nonlocal run
            if run is None:
                return
            start_pc, end_pc, lin0, cyc0, text, dcyc, n = run
            if n == 1:
                sym = self.symbols.name_for(start_pc)
                pc_str = f"${start_pc:04x} ({sym})" if sym else f"${start_pc:04x}"
                lines.append(f"{pc_str:<16}  {text:<18}  LIN={lin0:03d} CYC={cyc0:03d} +{dcyc}")
            else:
                lines.append(
                    f"${start_pc:04x}..${end_pc:04x}  {n}x {text}  "
                    f"LIN={lin0:03d} CYC={cyc0:03d} +{n * dcyc}"
                )
            run = None

        for _ in range(count):
            pc = prev_regs.get("PC", self._pc)
            lin0 = prev_regs.get("LIN", 0)
            cyc0 = prev_regs.get("CYC", 0)
            data = self.mem(pc, min(3, 0x10000 - pc))
            text, _ = disasm_one(data, 0, pc, symbols=self.symbols)
            stop = self.next() if step_over else self.step()
            lin1 = stop.regs.get("LIN", 0)
            cyc1 = stop.regs.get("CYC", 0)
            sub = ((lin1 * cpl + cyc1) - (lin0 * cpl + cyc0)) % frame_cycles
            if step_over:
                cyc = self._cpu_cycle()
                approx = cyc - prev_cyc
                dcyc = round((approx - sub) / frame_cycles) * frame_cycles + sub
                prev_cyc = cyc
            else:
                dcyc = sub
            changed = " ".join(
                f"{k}={stop.regs[k]:02x}"
                for k in ("A", "X", "Y", "SP")
                if k in stop.regs and stop.regs[k] != prev_regs.get(k)
            )
            if collapse and not changed:
                if run is not None and run[4] == text and run[5] == dcyc:
                    run = (run[0], pc, run[2], run[3], text, dcyc, run[6] + 1)
                else:
                    _flush()
                    run = (pc, pc, lin0, cyc0, text, dcyc, 1)
            else:
                _flush()
                sym = self.symbols.name_for(pc)
                pc_str = f"${pc:04x} ({sym})" if sym else f"${pc:04x}"
                suffix = f"  {changed}" if changed else ""
                lines.append(
                    f"{pc_str:<16}  {text:<18}  LIN={lin0:03d} CYC={cyc0:03d} +{dcyc}{suffix}"
                )
            prev_regs = stop.regs
        _flush()
        return _Text("\n".join(lines))

    def history(self, count: int = 20, memspace: int = 0) -> _Text:
        """Return formatted disassembly lines for up to `count` recent CPU instructions."""
        lines: list[str] = []
        for r, cycle, instr in self._read_history(count, memspace=memspace):
            pc = r.get("PC", 0)
            if instr:
                text, size = disasm_one(instr, 0, pc, symbols=self.symbols)
                raw_hex = " ".join(f"{b:02x}" for b in instr[:size])
            else:
                text, raw_hex = "", ""
            lines.append(
                f"${pc:04x}  {raw_hex:<8}  {text:<18}  "
                f"A={r.get('A', 0):02x} X={r.get('X', 0):02x} "
                f"Y={r.get('Y', 0):02x} SP={r.get('SP', 0):02x}  cyc={cycle}"
            )
        return _Text("\n".join(lines))
