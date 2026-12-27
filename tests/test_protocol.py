"""Unit tests for Binary Monitor v2 framing, multi-packet collection, and error decoding."""

from __future__ import annotations

import socket
import struct
import threading
import time
from unittest.mock import patch

import pytest
from vice_driver import SymbolTable, Vice
from vice_driver.protocol import (
    API_VERSION,
    CMD_CHECKPOINT_LIST,
    CMD_EXIT,
    CMD_PING,
    ERR_CMD_INVALID_TYPE,
    ERR_INVALID_MEMSPACE,
    ERR_INVALID_PARAMETER,
    ERR_OBJECT_MISSING,
    ERR_OK,
    EVENT_ID,
    REQ_HEADER,
    RESP_CHECKPOINT_INFO,
    RESP_HEADER,
    RESP_JAM,
    RESP_REGISTER_INFO,
    RESP_RESUMED,
    RESP_STOPPED,
    STX,
    Connection,
    Packet,
    ViceError,
    decode_checkpoint_info,
    decode_register_info,
    encode_command,
)


def _pack_response(resp_type: int, err: int, req_id: int, body: bytes = b"") -> bytes:
    return RESP_HEADER.pack(STX, API_VERSION, len(body), resp_type, err, req_id) + body


def _pack_checkpoint(cp_id: int, start: int, end: int, hit: bool = False) -> bytes:
    return struct.pack(
        "<IBHHBBBBIIBB",
        cp_id,
        1 if hit else 0,
        start,
        end,
        1,  # stop
        1,  # enabled
        0x04,  # exec
        0,  # temporary
        0,  # hit_count
        0,  # ignore_count
        0,  # has_cond
        0,  # memspace
    )


def _start_mock_server(handler):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _serve() -> None:
        conn, _ = srv.accept()
        with conn:
            handler(conn)
        srv.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    return port, t


def test_encode_command_framing() -> None:
    pkt = encode_command(CMD_PING, body=b"", req_id=42)
    stx, api, body_len, req_id, cmd = REQ_HEADER.unpack(pkt)
    assert stx == STX
    assert api == API_VERSION
    assert body_len == 0
    assert req_id == 42
    assert cmd == CMD_PING


def test_vice_error_names() -> None:
    assert "OBJECT_MISSING" in str(ViceError(ERR_OBJECT_MISSING))
    assert "INVALID_MEMSPACE" in str(ViceError(ERR_INVALID_MEMSPACE))
    assert "INVALID_PARAMETER" in str(ViceError(ERR_INVALID_PARAMETER))
    err = ViceError(ERR_CMD_INVALID_TYPE, "KEYMATRIX_SET")
    assert err.code == ERR_CMD_INVALID_TYPE
    assert "INVALID_TYPE" in str(err)
    assert "KEYMATRIX_SET" in str(err)


def test_decode_register_info() -> None:
    body = struct.pack("<H", 2)
    body += struct.pack("<BBH", 3, 3, 0x080D)  # PC
    body += struct.pack("<BBH", 3, 0, 0x42)  # A
    assert decode_register_info(body) == [(3, 0x080D), (0, 0x42)]


def test_decode_checkpoint_info() -> None:
    raw = _pack_checkpoint(cp_id=7, start=0x1000, end=0x1002, hit=True)
    info = decode_checkpoint_info(raw)
    assert info["id"] == 7
    assert info["hit"] is True
    assert info["start"] == 0x1000
    assert info["end"] == 0x1002
    assert info["op"] == 0x04


def test_connection_multipacket_and_events() -> None:
    events: list[Packet] = []

    def _handler(sock: socket.socket) -> None:
        hdr = sock.recv(REQ_HEADER.size)
        _, _, body_len, req_id, cmd = REQ_HEADER.unpack(hdr)
        if body_len:
            sock.recv(body_len)
        assert cmd == CMD_CHECKPOINT_LIST
        sock.sendall(_pack_response(RESP_REGISTER_INFO, ERR_OK, EVENT_ID, struct.pack("<H", 0)))
        sock.sendall(_pack_response(RESP_STOPPED, ERR_OK, EVENT_ID, struct.pack("<H", 0x080D)))
        sock.sendall(
            _pack_response(
                RESP_CHECKPOINT_INFO, ERR_OK, req_id, _pack_checkpoint(1, 0x080D, 0x080D)
            )
        )
        sock.sendall(
            _pack_response(
                RESP_CHECKPOINT_INFO, ERR_OK, req_id, _pack_checkpoint(2, 0x0900, 0x0905)
            )
        )
        sock.sendall(_pack_response(CMD_CHECKPOINT_LIST, ERR_OK, req_id, struct.pack("<I", 2)))

    port, t = _start_mock_server(_handler)
    conn = Connection("127.0.0.1", port, timeout=5.0, on_event=events.append)
    try:
        final, intermediates = conn.request(CMD_CHECKPOINT_LIST, cmd_name="CHECKPOINT_LIST")
        assert final.resp_type == CMD_CHECKPOINT_LIST
        assert struct.unpack("<I", final.body)[0] == 2
        assert len(intermediates) == 2
        assert [decode_checkpoint_info(p.body)["id"] for p in intermediates] == [1, 2]
        assert [e.resp_type for e in events] == [RESP_REGISTER_INFO, RESP_STOPPED]
    finally:
        conn.close()
        t.join(timeout=2.0)


def test_connection_raises_vice_error() -> None:
    def _handler(sock: socket.socket) -> None:
        hdr = sock.recv(REQ_HEADER.size)
        _, _, _, req_id, _ = REQ_HEADER.unpack(hdr)
        sock.sendall(_pack_response(0, ERR_CMD_INVALID_TYPE, req_id))

    port, t = _start_mock_server(_handler)
    conn = Connection("127.0.0.1", port, timeout=5.0)
    try:
        with pytest.raises(ViceError) as exc_info:
            conn.request(CMD_PING, cmd_name="FAKE")
        assert exc_info.value.code == ERR_CMD_INVALID_TYPE
    finally:
        conn.close()
        t.join(timeout=2.0)


def test_request_immediate_disconnect_raises_connection_error() -> None:
    def _handler(sock: socket.socket) -> None:
        sock.recv(REQ_HEADER.size)

    port, t = _start_mock_server(_handler)
    conn = Connection("127.0.0.1", port, timeout=5.0)
    try:
        with pytest.raises(ConnectionError, match="VICE closed connection"):
            conn.request(CMD_PING, cmd_name="PING")
        assert conn._pending == {}
    finally:
        conn.close()
        t.join(timeout=2.0)


def test_request_timeout_cleans_pending() -> None:
    stop_srv = threading.Event()

    def _handler(sock: socket.socket) -> None:
        sock.recv(REQ_HEADER.size)
        stop_srv.wait(timeout=2.0)

    port, t = _start_mock_server(_handler)
    conn = Connection("127.0.0.1", port, timeout=5.0)
    try:
        with pytest.raises(TimeoutError):
            conn.request(CMD_PING, cmd_name="PING", timeout=0.05)
        assert conn._pending == {}
    finally:
        stop_srv.set()
        conn.close()
        t.join(timeout=2.0)


def _make_bare_vice(conn: Connection | None = None) -> Vice:
    v = Vice.__new__(Vice)
    v._cond = threading.Condition()
    v._paused = True
    v._stop_seq = 0
    v._pc = 0x1000
    v._cached_regs = {"PC": 0x1000}
    v._last_cp_id = None
    v._hit_ids = set()
    v._jammed = False
    v._exited = False
    v._cont_fut = None
    v.reg_meta = {}
    v._reg_name_to_id = {}
    v._proc = None
    v.symbols = SymbolTable()
    if conn is not None:
        v._conn = conn
    return v


def test_jam_followed_by_stopped_preserves_jammed() -> None:
    v = _make_bare_vice()
    v._handle_event(Packet(resp_type=RESP_JAM, err=ERR_OK, req_id=EVENT_ID, body=b""))
    v._handle_event(
        Packet(resp_type=RESP_STOPPED, err=ERR_OK, req_id=EVENT_ID, body=struct.pack("<H", 0xC000))
    )
    stop = v._make_stop("halted")
    assert stop.jammed is True
    assert stop.reason == "jammed"
    assert stop.pc == 0xC000
    assert repr(stop) == "Stop(jammed, pc=$c000)"

    v._handle_event(
        Packet(resp_type=RESP_RESUMED, err=ERR_OK, req_id=EVENT_ID, body=struct.pack("<H", 0xC000))
    )
    assert v._jammed is False


def test_cont_disconnect_raises_connection_error() -> None:
    def _handler(sock: socket.socket) -> None:
        hdr = sock.recv(REQ_HEADER.size)
        _, _, _, req_id, cmd = REQ_HEADER.unpack(hdr)
        assert cmd == CMD_EXIT
        sock.sendall(_pack_response(CMD_EXIT, ERR_OK, req_id))
        sock.sendall(_pack_response(RESP_RESUMED, ERR_OK, EVENT_ID, struct.pack("<H", 0x1000)))
        time.sleep(0.05)

    port, t = _start_mock_server(_handler)
    v = _make_bare_vice(Connection("127.0.0.1", port, timeout=5.0))
    v._conn._on_event = v._handle_event
    v._conn._on_close = v._handle_close
    try:
        with pytest.raises(ConnectionError, match="closed connection while running"):
            v.cont(timeout=2.0)
    finally:
        v.close()
        t.join(timeout=2.0)


def test_cont_keyboard_interrupt_recovers_with_ping() -> None:
    received_cmds: list[int] = []

    def _handler(sock: socket.socket) -> None:
        for _ in range(2):
            hdr = sock.recv(REQ_HEADER.size)
            if not hdr:
                break
            _, _, _, req_id, cmd = REQ_HEADER.unpack(hdr)
            received_cmds.append(cmd)
            sock.sendall(_pack_response(cmd, ERR_OK, req_id))
            if cmd == CMD_EXIT:
                sock.sendall(
                    _pack_response(RESP_RESUMED, ERR_OK, EVENT_ID, struct.pack("<H", 0x1000))
                )
            elif cmd == CMD_PING:
                sock.sendall(
                    _pack_response(RESP_STOPPED, ERR_OK, EVENT_ID, struct.pack("<H", 0x1002))
                )

    port, t = _start_mock_server(_handler)
    v = _make_bare_vice(Connection("127.0.0.1", port, timeout=5.0))
    v._conn._on_event = v._handle_event
    v._conn._on_close = v._handle_close
    try:
        real_wait = v._wait_stop_after

        def _interrupt_first(seq: int, timeout: float | None = None) -> bool:
            if seq == 0:
                raise KeyboardInterrupt
            return real_wait(seq, timeout=timeout)

        with (
            patch.object(v, "_wait_stop_after", side_effect=_interrupt_first),
            pytest.raises(KeyboardInterrupt),
        ):
            v.cont(timeout=2.0)

        assert received_cmds == [CMD_EXIT, CMD_PING]
        assert v._paused is True
        assert v._pc == 0x1002
    finally:
        v.close()
        t.join(timeout=2.0)
