"""High-level pysess-friendly client for VICE Binary Monitor v2."""

from __future__ import annotations

import contextlib
import os
import struct
import threading
from collections.abc import Generator
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Literal, Self

from .protocol import (
    CMD_ADVANCE_INSTRUCTIONS,
    CMD_AUTOSTART,
    CMD_BANKS_AVAILABLE,
    CMD_CPUHISTORY_GET,
    CMD_EXECUTE_UNTIL_RETURN,
    CMD_EXIT,
    CMD_MEM_GET,
    CMD_MEM_SET,
    CMD_PALETTE_GET,
    CMD_PING,
    CMD_QUIT,
    CMD_REGISTERS_AVAILABLE,
    CMD_REGISTERS_GET,
    CMD_REGISTERS_SET,
    CMD_RESET,
    CMD_VICE_INFO,
    RESP_CHECKPOINT_INFO,
    RESP_JAM,
    RESP_REGISTER_INFO,
    RESP_RESUMED,
    RESP_STOPPED,
    Connection,
    Packet,
    decode_checkpoint_info,
    decode_register_info,
    iter_sized_items,
)


class _Text(str):
    """str subclass whose repr() renders multi-line text cleanly in pysess."""

    def __repr__(self) -> str:
        return str(self)


@dataclass
class Stop:
    """Compact summary of a VICE stop/pause event."""

    reason: str
    pc: int
    regs: dict[str, int]
    cp_id: int | None = None
    jammed: bool = False
    exited: bool = False

    def __repr__(self) -> str:
        if self.exited:
            return "Stop(exited)"
        if self.jammed:
            return f"Stop(jammed, pc=${self.pc:04x})"
        head = f"{self.reason}={self.cp_id}" if self.cp_id is not None else self.reason
        return f"Stop({head}, pc=${self.pc:04x})"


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
        self._jammed = False
        self._exited = False
        self._cont_fut: Future[Stop] | None = None

        self.vice_version: tuple[int, ...] = ()
        self.banks: dict[str, int] = {}
        self.reg_meta: dict[int, tuple[str, int]] = {}
        self._reg_name_to_id: dict[str, int] = {}
        self.palette: list[tuple[int, int, int]] = []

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
        """Close the Binary Monitor socket cleanly."""
        self._conn.close()
        with self._cond:
            self._cond.notify_all()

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
                self._stop_seq += 1
                self._cond.notify_all()
            elif pkt.resp_type == RESP_RESUMED:
                self._paused = False
                self._jammed = False
                self._last_cp_id = None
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
        if exited:
            return Stop(reason="exited", pc=pc, regs=regs, exited=True)
        if jammed:
            return Stop(reason="jammed", pc=pc, regs=regs, jammed=True)
        if cp_id is not None:
            return Stop(reason="cp", pc=pc, regs=regs, cp_id=cp_id)
        return Stop(reason=fallback_reason, pc=pc, regs=regs)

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
        self._conn.request(CMD_EXIT, cmd_name="EXIT")
        try:
            stopped = self._wait_stop_after(seq, timeout=timeout)
        except KeyboardInterrupt:
            self._pause_and_sync(seq)
            raise
        if not stopped:
            self._pause_and_sync(seq)
            stop = self._make_stop("halted")
            raise TimeoutError(f"cont timed out after {timeout}s (halted at ${stop.pc:04x})")
        with self._cond:
            disconnected = self._conn.closed and self._stop_seq <= seq
        if disconnected:
            raise ConnectionError("VICE closed connection while running")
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
        body = struct.pack("<BHB", 1 if run else 0, file_index, len(encoded)) + encoded
        self._conn.request(CMD_AUTOSTART, body=body, cmd_name="AUTOSTART")

    def quit(self) -> None:
        """Ask VICE to exit cleanly and close the connection."""
        with contextlib.suppress(ConnectionError, OSError):
            self._conn.request(CMD_QUIT, cmd_name="QUIT", timeout=2.0)
        with self._cond:
            self._exited = True
            self._cond.notify_all()
        self.close()

    def _mem_header(
        self,
        addr: int,
        length: int,
        bank: str | int,
        memspace: int,
        sidefx: bool,
    ) -> bytes:
        if length <= 0:
            raise ValueError(f"length must be positive, got {length}")
        if addr < 0 or addr > 0xFFFF:
            raise ValueError(f"addr out of range: {addr:#x}")
        end = addr + length - 1
        if end > 0xFFFF:
            raise ValueError(f"range ${addr:04x}-${end:04x} exceeds $ffff")
        bank_id = self._resolve_bank(bank)
        return struct.pack("<BHHBH", 1 if sidefx else 0, addr, end, memspace, bank_id)

    def mem(
        self,
        addr: int,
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
        return pkt.body[2 : 2 + resp_len]

    def poke(
        self,
        addr: int,
        data: bytes | bytearray | int,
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
        addr: int,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> int:
        """Read a single unsigned byte from `addr`."""
        return self.mem(addr, 1, bank=bank, memspace=memspace, sidefx=sidefx)[0]

    def u16(
        self,
        addr: int,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> int:
        """Read a little-endian 16-bit word from `addr`."""
        raw = self.mem(addr, 2, bank=bank, memspace=memspace, sidefx=sidefx)
        return raw[0] | (raw[1] << 8)

    def hexdump(
        self,
        addr: int,
        length: int = 64,
        bank: str | int = "cpu",
        memspace: int = 0,
        sidefx: bool = False,
    ) -> _Text:
        """Return a formatted hex + ASCII dump of memory."""
        data = self.mem(addr, length, bank=bank, memspace=memspace, sidefx=sidefx)
        lines: list[str] = []
        for offset in range(0, len(data), 16):
            chunk = data[offset : offset + 16]
            hex_part = " ".join(f"{b:02x}" for b in chunk)
            ascii_part = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
            lines.append(f"${addr + offset:04x}: {hex_part:<47}  {ascii_part}")
        return _Text("\n".join(lines))

    def regs(self, memspace: int = 0) -> dict[str, int]:
        """Read CPU registers for `memspace` (default 0 = main 6510 CPU)."""
        self._check_not_running()
        pkt, _ = self._conn.request(
            CMD_REGISTERS_GET,
            body=struct.pack("<B", memspace),
            cmd_name="REGISTERS_GET",
        )
        mapped = self._map_regs(decode_register_info(pkt.body))
        if memspace == 0:
            with self._cond:
                self._cached_regs.update(mapped)
                if "PC" in mapped:
                    self._pc = mapped["PC"]
        return mapped

    def set_reg(self, memspace: int = 0, **values: int) -> dict[str, int]:
        """Set one or more CPU registers by case-insensitive name (e.g. a=0x42, pc=0x080d)."""
        self._check_not_running()
        if not values:
            return self.regs(memspace=memspace)
        items = bytearray()
        for name, val in values.items():
            reg_id = self._reg_name_to_id.get(name.lower())
            if reg_id is None:
                available = sorted(n for n, _ in self.reg_meta.values())
                raise ValueError(f"Unknown register {name!r}; available: {available}")
            items += struct.pack("<BBH", 3, reg_id, val & 0xFFFF)
        body = struct.pack("<BH", memspace, len(values)) + bytes(items)
        pkt, _ = self._conn.request(
            CMD_REGISTERS_SET,
            body=body,
            expected_resp=RESP_REGISTER_INFO,
            cmd_name="REGISTERS_SET",
        )
        mapped = self._map_regs(decode_register_info(pkt.body))
        if memspace == 0:
            with self._cond:
                self._cached_regs.update(mapped)
                if "PC" in mapped:
                    self._pc = mapped["PC"]
        return mapped

    def history(self, count: int = 20, memspace: int = 0) -> list[dict[str, Any]]:
        """Return up to `count` recent CPU execution history entries."""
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
        entries: list[dict[str, Any]] = []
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
            entries.append(
                {
                    "regs": self._map_regs(raw_regs),
                    "cycle": cycle,
                    "bytes": instr,
                }
            )
            pos = item_end
        return entries
