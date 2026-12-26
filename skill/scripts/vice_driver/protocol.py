"""VICE Binary Monitor v2 packet framing, transport, and low-level decoders."""

from __future__ import annotations

import contextlib
import socket
import struct
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

STX = 0x02
API_VERSION = 0x02
EVENT_ID = 0xFFFFFFFF

# Commands (client -> VICE)
CMD_INVALID = 0x00
CMD_MEM_GET = 0x01
CMD_MEM_SET = 0x02
CMD_CHECKPOINT_GET = 0x11
CMD_CHECKPOINT_SET = 0x12
CMD_CHECKPOINT_DELETE = 0x13
CMD_CHECKPOINT_LIST = 0x14
CMD_CHECKPOINT_TOGGLE = 0x15
CMD_CONDITION_SET = 0x22
CMD_REGISTERS_GET = 0x31
CMD_REGISTERS_SET = 0x32
CMD_DUMP = 0x41
CMD_UNDUMP = 0x42
CMD_RESOURCE_GET = 0x51
CMD_RESOURCE_SET = 0x52
CMD_ADVANCE_INSTRUCTIONS = 0x71
CMD_KEYBOARD_FEED = 0x72
CMD_EXECUTE_UNTIL_RETURN = 0x73
CMD_KEYMATRIX_SET = 0x74
CMD_PING = 0x81
CMD_BANKS_AVAILABLE = 0x82
CMD_REGISTERS_AVAILABLE = 0x83
CMD_DISPLAY_GET = 0x84
CMD_VICE_INFO = 0x85
CMD_CPUHISTORY_GET = 0x86
CMD_PALETTE_GET = 0x91
CMD_JOYPORT_SET = 0xA2
CMD_JOYSTICK_SET = 0xA3
CMD_USERPORT_SET = 0xB2
CMD_EXIT = 0xAA
CMD_QUIT = 0xBB
CMD_RESET = 0xCC
CMD_AUTOSTART = 0xDD

# Distinct response / async event IDs (other responses reuse their CMD_* value)
RESP_INVALID = 0x00
RESP_CHECKPOINT_INFO = 0x11
RESP_REGISTER_INFO = 0x31
RESP_JAM = 0x61
RESP_STOPPED = 0x62
RESP_RESUMED = 0x63

# Error codes
ERR_OK = 0x00
ERR_OBJECT_MISSING = 0x01
ERR_INVALID_MEMSPACE = 0x02
ERR_CMD_INVALID_LENGTH = 0x80
ERR_INVALID_PARAMETER = 0x81
ERR_CMD_INVALID_API_VERSION = 0x82
ERR_CMD_INVALID_TYPE = 0x83
ERR_CMD_FAILURE = 0x8F

ERROR_NAMES: dict[int, str] = {
    ERR_OBJECT_MISSING: "OBJECT_MISSING",
    ERR_INVALID_MEMSPACE: "INVALID_MEMSPACE",
    ERR_CMD_INVALID_LENGTH: "CMD_INVALID_LENGTH",
    ERR_INVALID_PARAMETER: "INVALID_PARAMETER",
    ERR_CMD_INVALID_API_VERSION: "CMD_INVALID_API_VERSION",
    ERR_CMD_INVALID_TYPE: "CMD_INVALID_TYPE",
    ERR_CMD_FAILURE: "CMD_FAILURE",
}

REQ_HEADER = struct.Struct("<BBIIB")
RESP_HEADER = struct.Struct("<BBIBBI")


class ViceError(RuntimeError):
    """Error returned by VICE Binary Monitor."""

    def __init__(self, code: int, message: str = "") -> None:
        self.code = code
        name = ERROR_NAMES.get(code, f"UNKNOWN_0x{code:02x}")
        detail = f"VICE error 0x{code:02x} ({name})"
        if message:
            detail = f"{detail}: {message}"
        super().__init__(detail)


@dataclass(slots=True)
class Packet:
    """Decoded VICE -> client packet."""

    resp_type: int
    err: int
    req_id: int
    body: bytes


def encode_command(cmd: int, body: bytes = b"", req_id: int = 1) -> bytes:
    """Encode a Binary Monitor v2 command packet."""
    return REQ_HEADER.pack(STX, API_VERSION, len(body), req_id, cmd) + body


def iter_sized_items(body: bytes, offset: int = 0) -> Iterator[bytes]:
    """Yield payloads from VICE's ``u16 count`` + ``(u8 item_size, payload)`` array format."""
    if len(body) - offset < 2:
        return
    (count,) = struct.unpack_from("<H", body, offset)
    pos = offset + 2
    for _ in range(count):
        if pos >= len(body):
            break
        item_size = body[pos]
        pos += 1
        end = pos + item_size
        if end > len(body):
            break
        yield body[pos:end]
        pos = end


def decode_register_info(body: bytes) -> list[tuple[int, int]]:
    """Decode REGISTER_INFO (0x31) payload into [(reg_id, value), ...]."""
    if len(body) < 2:
        raise ValueError(f"REGISTER_INFO body too short: {len(body)} bytes")
    items: list[tuple[int, int]] = []
    for item in iter_sized_items(body):
        if len(item) < 3:
            raise ValueError(f"Invalid REGISTER_INFO item size {len(item)}")
        reg_id = item[0]
        (val,) = struct.unpack_from("<H", item, 1)
        items.append((reg_id, val))
    return items


def decode_checkpoint_info(body: bytes) -> dict[str, Any]:
    """Decode CHECKPOINT_INFO (0x11) payload (23 bytes)."""
    if len(body) < 23:
        raise ValueError(f"CHECKPOINT_INFO body too short: {len(body)} bytes")
    cp_id, hit, start, end, stop, enabled, op, temp, hit_count, ignore_count, has_cond, memspace = (
        struct.unpack_from("<IBHHBBBBIIBB", body, 0)
    )
    return {
        "id": cp_id,
        "hit": bool(hit),
        "start": start,
        "end": end,
        "stop": bool(stop),
        "enabled": bool(enabled),
        "op": op,
        "temporary": bool(temp),
        "hit_count": hit_count,
        "ignore_count": ignore_count,
        "has_cond": bool(has_cond),
        "memspace": memspace,
    }


@dataclass(slots=True)
class _PendingRequest:
    expected_resp: int
    event: threading.Event = field(default_factory=threading.Event)
    intermediates: list[Packet] = field(default_factory=list)
    final: Packet | None = None
    error: BaseException | None = None


class Connection:
    """Thread-safe Binary Monitor v2 TCP connection with background reader thread."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float = 10.0,
        on_event: Callable[[Packet], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.default_timeout = timeout
        self._on_event = on_event
        self._on_close = on_close
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(None)
        self._send_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[int, _PendingRequest] = {}
        self._next_id = 0
        self._closed = False
        self._reader = threading.Thread(
            target=self._reader_loop,
            name="vice-binmon-reader",
            daemon=True,
        )
        self._reader.start()

    @property
    def closed(self) -> bool:
        return self._closed

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray(n)
        view = memoryview(buf)
        got = 0
        while got < n:
            chunk = self._sock.recv_into(view[got:], n - got)
            if chunk == 0:
                raise ConnectionError("VICE closed connection")
            got += chunk
        return bytes(buf)

    def _read_packet(self) -> Packet:
        hdr = self._recv_exact(RESP_HEADER.size)
        stx, api, body_len, resp_type, err, req_id = RESP_HEADER.unpack(hdr)
        if stx != STX:
            raise ConnectionError(f"Unexpected STX byte 0x{stx:02x} (expected 0x{STX:02x})")
        if api != API_VERSION:
            raise ConnectionError(
                f"Unexpected API version 0x{api:02x} (expected 0x{API_VERSION:02x})"
            )
        body = self._recv_exact(body_len) if body_len > 0 else b""
        return Packet(resp_type=resp_type, err=err, req_id=req_id, body=body)

    def _reader_loop(self) -> None:
        exc: BaseException | None = None
        try:
            while not self._closed:
                pkt = self._read_packet()
                if pkt.req_id == EVENT_ID:
                    if self._on_event is not None:
                        with contextlib.suppress(Exception):
                            self._on_event(pkt)
                    continue
                self._dispatch_response(pkt)
        except BaseException as err:
            exc = err
        finally:
            self._closed = True
            self._fail_all_pending(exc or ConnectionError("VICE connection closed"))
            if self._on_close is not None:
                with contextlib.suppress(Exception):
                    self._on_close()

    def _dispatch_response(self, pkt: Packet) -> None:
        with self._pending_lock:
            pending = self._pending.get(pkt.req_id)
            if pending is None or pending.final is not None or pending.error is not None:
                return
            if pkt.err != ERR_OK or pkt.resp_type == pending.expected_resp:
                pending.final = pkt
                pending.event.set()
            else:
                pending.intermediates.append(pkt)

    def _fail_all_pending(self, exc: BaseException) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
        for pending in items:
            if pending.final is None and pending.error is None:
                pending.error = exc
                pending.event.set()

    def request(
        self,
        cmd: int,
        body: bytes = b"",
        expected_resp: int | None = None,
        timeout: float | None = None,
        cmd_name: str = "",
    ) -> tuple[Packet, list[Packet]]:
        """Send a command and wait for its response (plus any intermediate packets)."""
        label = cmd_name or f"0x{cmd:02x}"
        pending = _PendingRequest(expected_resp=cmd if expected_resp is None else expected_resp)
        with self._pending_lock:
            if self._closed:
                raise ConnectionError("VICE connection is closed")
            self._next_id = (self._next_id + 1) & 0xFFFFFFFF
            if self._next_id in (0, EVENT_ID):
                self._next_id = 1
            req_id = self._next_id
            self._pending[req_id] = pending
        raw = encode_command(cmd, body=body, req_id=req_id)
        try:
            with self._send_lock:
                self._sock.sendall(raw)
            wait_to = self.default_timeout if timeout is None else timeout
            if not pending.event.wait(timeout=wait_to):
                raise TimeoutError(f"VICE request {label} timed out after {wait_to}s")
            if pending.error is not None:
                raise pending.error
            pkt = pending.final
            if pkt is None:
                raise ConnectionError(f"No response received for request {label}")
            if pkt.err != ERR_OK:
                raise ViceError(pkt.err, label)
            return pkt, pending.intermediates
        finally:
            with self._pending_lock:
                self._pending.pop(req_id, None)

    def close(self) -> None:
        """Close the socket and unblock any waiting requests."""
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self._sock.close()
        self._fail_all_pending(ConnectionError("VICE connection closed"))
        if threading.current_thread() is not self._reader:
            self._reader.join(timeout=1.0)
