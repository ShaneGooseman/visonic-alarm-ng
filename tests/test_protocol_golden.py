"""Golden-frame regression harness for the Visonic protocol layer.

Purpose
-------
The protocol layer (``custom_components/visonic_alarm_ng/protocol``) does not import
``homeassistant``, so it can be executed standalone.  This harness drives the
*real* ``VisonicProtocol`` object and records:

* ``tx_queue``/``tx_frames``: exactly what would be written to the panel (or to
  the ``visonic_proxy`` bridge) for a fixed input.
* ``events``: the sequence of callbacks the protocol raises towards the client.
* ``state``: the panel/sensor/switch state the protocol ends up in.

The resulting snapshot is written to ``tests/golden/`` and committed.  Any
refactor that changes wire behaviour, event ordering or decoded state makes the
snapshot differ and the test fails.  This is the safety net used to prove that
performance work is behaviour preserving.

Refresh the snapshot deliberately with::

    python -m unittest tests.test_protocol_golden -v
    UPDATE_GOLDEN=1 python -m unittest tests.test_protocol_golden -v

The CRC routine is re-implemented here on purpose: the generated frames must not
depend on the code under test.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import unittest
from pathlib import Path
from typing import Any

VISONIC_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "visonic_alarm_ng"
if str(VISONIC_DIR) not in sys.path:
    sys.path.append(str(VISONIC_DIR))

from protocol.const import AlPanelMode  # noqa: E402
from protocol.enums import MessagePriority, Receive, Send  # noqa: E402
from protocol.visonic import VisonicProtocol  # noqa: E402

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

HEADER = 0x0D
FOOTER = 0x0A

# Timestamps must not leak into the snapshot, they are decoration not behaviour.
_TS_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?"
)


def _crc(data: bytes) -> int:
    """Compute the Visonic checksum independently of the code under test."""
    checksum = 0xFF - (sum(data) % 0xFF)
    return 0x00 if checksum == 0xFF else checksum


def frame(msg_type: int, data: bytes = b"") -> bytes:
    """Build a complete PDU: header, type, data, checksum, footer."""
    body = bytes([msg_type]) + data
    return bytes([HEADER]) + body + bytes([_crc(body)]) + bytes([FOOTER])


def _norm(value: Any) -> Any:
    """Make a value JSON serialisable and deterministic."""
    if isinstance(value, dict):
        return {str(k): _norm(v) for k, v in sorted(value.items(), key=lambda i: str(i[0]))}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_norm(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, bytes):
        return value.hex(" ")
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return _TS_RE.sub("<ts>", str(value))


class _FakeTransport:
    """Capture the bytes the protocol would push to the panel/proxy."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> None:  # noqa: D102
        self.writes.append(bytes(data))

    def close(self) -> None:  # noqa: D102
        self.closed = True

    def is_closing(self) -> bool:  # noqa: D102
        return self.closed

    def get_protocol(self) -> None:  # noqa: D102
        return None


def _queue_snapshot(proto: VisonicProtocol) -> list[list[Any]]:
    """Snapshot the pending send queue as a deterministic, sorted structure."""
    items: list[list[Any]] = []
    for priority, entry in list(proto.SendQueue._queue):  # noqa: SLF001 - test introspection
        command = entry.command
        items.append(
            [
                int(priority),
                command.msg if command is not None else "RAW",
                command.data.hex(" ") if command is not None else entry.raw.hex(" "),
                [[int(pos), bytes(opt).hex(" ")] for pos, opt in (entry.options or [])],
                sorted(int(r) for r in entry.response),
            ]
        )
    items.sort(key=repr)
    return items


# A5/A7/A3/A6/A0/AB/AC/AD are fixed 15 byte PDUs -> 11 data bytes.
_FIXED_15 = (0xA0, 0xA3, 0xA5, 0xA6, 0xA7, 0xAB, 0xAC, 0xAD)
# Control PDUs with length 0: they terminate on the footer.
_SHORT = (0x02, 0x06, 0x07, 0x08, 0x0B, 0x0F, 0x1F)
# Fixed 14 byte PDUs -> 10 data bytes.
_FIXED_14 = (0x25, 0x33, 0x3C)
# Proxy PDUs.
_PROXY = {0xE0: 7, 0xE1: 3}


def _rx_stream() -> list[bytes]:
    """Return the frame stream used for the receive-side golden snapshot.

    ``_handle_msgtypeA7`` is deliberately excluded: it does ``from .. import``
    which only resolves when the module is imported as
    ``custom_components.visonic_alarm_ng.protocol.visonic`` (i.e. inside Home Assistant),
    not standalone.  Its routing is covered by the dispatch snapshot below.
    """
    frames: list[bytes] = []
    # PANEL_INFO first so the protocol knows it is a PowerMaster30 (PanelType 8):
    # this enables the isPowerMaster() branches in every later handler.
    frames.append(frame(0x3C, bytes([0x00, 0x00, 0x00, 0x00, 0x3F, 0x08, 0x00, 0x00, 0x00, 0x00])))
    for msg_type in _SHORT:
        frames.append(frame(msg_type))
    for msg_type in _FIXED_14:
        frames.append(frame(msg_type, bytes(10)))
    for msg_type in _FIXED_15:
        if msg_type in (0xA3, 0xA6, 0xA7):
            continue  # A3/A6 handled below; A7 needs the HA package root
        frames.append(frame(msg_type, bytes(11)))
    # Zone names and zone types with a valid message count (1) and sequence (1):
    # _handle_msgtypeA3/A6 compute offset = 8 * (sequence - 1) and do not
    # validate it, so a zero sequence raises IndexError inside the handler.
    frames.append(frame(0xA3, bytes([0x01, 0x01]) + bytes(9)))
    frames.append(frame(0xA6, bytes([0x01, 0x01]) + bytes([0x1E] * 9)))
    for msg_type, data_len in _PROXY.items():
        frames.append(frame(msg_type, bytes(data_len)))
    # A repeat of the same A5 exercises the same-packet counter path.
    frames.append(frame(0xA5, bytes(11)))
    # Zone names / types / status with a little payload variety: zone 1 alive.
    frames.append(frame(0xA5, bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])))
    # A Powerlink keepalive: AB 03 ... 43 (what the proxy forwards).
    frames.append(frame(0xAB, bytes([0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x43])))
    # A truncated/garbage tail must be resynchronised, not raise.
    frames.append(bytes([HEADER, 0xFF, 0x00]))
    frames.append(frame(0x02))
    return frames


class TestProtocolGolden(unittest.IsolatedAsyncioTestCase):
    """Lock the observable behaviour of the protocol layer."""

    async def asyncSetUp(self) -> None:
        self.transport = _FakeTransport()
        self.events: list[list[Any]] = []
        self.proto = VisonicProtocol(
            panelConfig={},
            panel_id=0,
            loop=asyncio.get_running_loop(),
        )
        self.proto.transport = self.transport
        self.proto.firstCmdSent = True
        self.proto.onPanelChange(self._on_event)

    def _on_event(self, event_id: Any, payload: Any) -> None:
        self.events.append([getattr(event_id, "name", str(event_id)), _norm(payload)])

    async def _drain_queue(self) -> None:
        """Flush callbacks scheduled with call_soon_threadsafe."""
        for _ in range(4):
            await asyncio.sleep(0)

    def _state(self) -> dict[str, Any]:
        return {
            "panel_mode": self.proto.PanelMode.name,
            "panel_type": self.proto.PanelType,
            "panel_model": self.proto.PanelModel,
            "power_master": self.proto.PowerMaster,
            "partitions": sorted(self.proto.getPartitionsInUse() or []),
            "panel_status_dict": _norm(self.proto.getPanelStatusDict()),
            "sensors": _norm(self.proto.dumpSensorsToStringList()),
            "switches": _norm(self.proto.dumpSwitchesToStringList()),
        }

    async def _run_rx(self, mode: AlPanelMode, snapshot_name: str) -> None:
        """Drive the receive path in a given panel mode and compare the snapshot."""
        self.proto.PanelMode = mode
        self.proto.EnableB0ReceiveProcessing = True

        records: list[list[str]] = []

        class _Collector(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:  # noqa: D102
                records.append([record.levelname, _TS_RE.sub("<ts>", record.getMessage())])

        target_logger = logging.getLogger("protocol.visonic")
        collector = _Collector()
        old_level = target_logger.level
        target_logger.addHandler(collector)
        target_logger.setLevel(logging.DEBUG)
        try:
            for pdu in _rx_stream():
                for byte in pdu:
                    # Called directly (not through data_received) so that an exception
                    # inside a message handler fails the test instead of being logged.
                    self.proto._handle_received_byte(byte)  # noqa: SLF001
            await self._drain_queue()
        finally:
            target_logger.removeHandler(collector)
            target_logger.setLevel(old_level)

        snapshot = {
            "events": self.events,
            "tx_queue": _queue_snapshot(self.proto),
            "state": self._state(),
            "log": records,
        }
        self._assert_golden(snapshot_name, snapshot)

    async def test_rx_stream_snapshot_powerlink(self) -> None:
        """Normal PowerLink mode: AB messages processed, sensors/events decoded."""
        await self._run_rx(AlPanelMode.POWERLINK, "protocol_rx_powerlink.json")

    async def test_rx_stream_snapshot_powerlink_bridged(self) -> None:
        """PowerLink bridge mode: the exact mode used with visonic_proxy."""
        await self._run_rx(AlPanelMode.POWERLINK_BRIDGED, "protocol_rx_bridged.json")

    async def test_tx_queue_snapshot(self) -> None:
        """The exact messages and priorities queued for a fixed command set."""
        pin = bytearray([0x12, 0x34])
        cases = [
            (Send.STATUS_SEN, MessagePriority.NORMAL, []),
            (Send.ZONENAME, MessagePriority.NORMAL, []),
            (Send.ZONETYPE, MessagePriority.NORMAL, []),
            (Send.ALIVE, MessagePriority.URGENT, []),
            (Send.EXIT, MessagePriority.URGENT, []),
            (Send.STOP, MessagePriority.IMMEDIATE, []),
            (Send.PANEL_DETAILS, MessagePriority.NORMAL, [[3, bytearray.fromhex("1234")]]),
            (Send.DOWNLOAD_DL, MessagePriority.NORMAL, [[3, bytearray.fromhex("1234")]]),
            (Send.ARM, MessagePriority.IMMEDIATE, [[3, bytearray([0x01])], [4, pin], [6, bytearray([0x01])]]),
            (Send.PL_BRIDGE, MessagePriority.IMMEDIATE, [[1, 1], [2, 0]]),
            (Send.PL_BRIDGE, MessagePriority.URGENT, [[1, 2], [2, 0]]),
            (Send.ARM, MessagePriority.IMMEDIATE, [[3, bytearray([0x01])], [4, pin], [6, bytearray([0x03])]]),
        ]
        for message, priority, options in cases:
            self.proto._add_message_to_send_queue(  # noqa: SLF001
                message, priority=priority, options=options
            )
        # A raw PDU, the form the bridge uses for forwarded traffic.
        self.proto._add_message_to_send_queue(  # noqa: SLF001
            bytearray([0xB0, 0x01, 0x17, 0x99, 0x01, 0xFF, 0x08, 0xFF, 0x99, 0x43])
        )
        await self._drain_queue()

        self._assert_golden("protocol_tx_queue.json", {"tx_queue": _queue_snapshot(self.proto)})

    async def test_despatcher_writes_exact_frame(self) -> None:
        """End-to-end: one queued raw PDU must be written verbatim to the wire.

        Raw entries are already complete frames (header/CRC/footer built by the
        caller, e.g. ``_create_B0_Data_Request``); ``sendPdu`` must not wrap them.
        """
        raw = frame(0xB0, bytes([0x01, 0x17, 0x99, 0x01, 0xFF, 0x08, 0xFF, 0x99, 0x43]))
        self.proto._start_despatcher()  # noqa: SLF001
        try:
            self.proto._add_message_to_send_queue(bytearray(raw))  # noqa: SLF001
            for _ in range(200):
                if self.transport.writes:
                    break
                await asyncio.sleep(0.01)
        finally:
            self.proto.suspendAllOperations = True
            if self.proto.despatcherTask is not None:
                self.proto.despatcherTask.cancel()
                await asyncio.gather(self.proto.despatcherTask, return_exceptions=True)
                self.proto.despatcherTask = None

        self.assertEqual([w.hex(" ") for w in self.transport.writes], [raw.hex(" ")])

    async def test_despatcher_wraps_command_frame(self) -> None:
        """A command entry must get header, CRC and footer added by ``sendPdu``."""
        self.proto._start_despatcher()  # noqa: SLF001
        try:
            self.proto._add_message_to_send_queue(Send.STOP)  # noqa: SLF001
            for _ in range(200):
                if self.transport.writes:
                    break
                await asyncio.sleep(0.01)
        finally:
            self.proto.suspendAllOperations = True
            if self.proto.despatcherTask is not None:
                self.proto.despatcherTask.cancel()
                await asyncio.gather(self.proto.despatcherTask, return_exceptions=True)
                self.proto.despatcherTask = None

        self.assertEqual(len(self.transport.writes), 1)
        written = self.transport.writes[0]
        self.assertEqual(written[0], HEADER)
        self.assertEqual(written[-1], FOOTER)
        self.assertEqual(written[-2], _crc(written[1:-2]))

    async def test_dispatch_routing_and_log_snapshot(self) -> None:
        """Which handler each receive type reaches, and the log text it emits.

        This is the contract of ``_handle_msgtype``: the decode table, the
        ``condition``/``pushchange`` flags and the (currently eagerly formatted)
        log messages.
        """
        proto = self.proto
        proto.PanelMode = AlPanelMode.POWERLINK

        handler_names = [
            name
            for name in dir(type(proto))
            if name.startswith("_handle_msgtype")
        ]
        recorded: list[str] = []

        def _make_recorder(name: str):
            def _recorder(*_args, **_kwargs):
                recorded.append(name)
                return False

            return _recorder

        originals = {name: getattr(proto, name) for name in handler_names}
        for name in handler_names:
            setattr(proto, name, _make_recorder(name))

        records: list[list[str]] = []

        class _Collector(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:  # noqa: D102
                records.append([record.levelname, _TS_RE.sub("<ts>", record.getMessage())])

        target_logger = logging.getLogger("protocol.visonic")
        collector = _Collector()
        old_level = target_logger.level
        target_logger.addHandler(collector)
        target_logger.setLevel(logging.DEBUG)

        snapshot: list[list[Any]] = []
        try:
            for msg_type in sorted({int(member) for member in Receive}):
                recorded.clear()
                records.clear()
                packet = frame(msg_type, bytes(11))
                result = proto._handle_msgtype(  # noqa: SLF001
                    packet, True, True, True, False
                )
                snapshot.append(
                    [f"0x{msg_type:02X}", recorded[:], result, records[:]]
                )
        finally:
            target_logger.removeHandler(collector)
            target_logger.setLevel(old_level)
            for name, original in originals.items():
                setattr(proto, name, original)

        self._assert_golden("protocol_dispatch.json", {"dispatch": snapshot})

    def _assert_golden(self, name: str, snapshot: Any) -> None:
        """Compare with the stored snapshot, or refresh it when UPDATE_GOLDEN=1."""
        GOLDEN_DIR.mkdir(exist_ok=True)
        path = GOLDEN_DIR / name
        text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
        # newline="\n" keeps the committed snapshots identical on Windows and Linux.
        if os.environ.get("UPDATE_GOLDEN") == "1" or not path.exists():
            path.write_text(text, encoding="utf-8", newline="\n")
            return
        stored = path.read_text(encoding="utf-8")
        if stored != text:
            # Keep the produced snapshot next to the stored one for diffing.
            (GOLDEN_DIR / f"{name}.actual").write_text(text, encoding="utf-8", newline="\n")
            self.fail(
                f"Golden snapshot changed: {name}\n"
                f"  stored: {path}\n"
                f"  actual: {GOLDEN_DIR / (name + '.actual')}\n"
                "Review the diff; if the change is intended set UPDATE_GOLDEN=1."
            )


if __name__ == "__main__":
    unittest.main()
