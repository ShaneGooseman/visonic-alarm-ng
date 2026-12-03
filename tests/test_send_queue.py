"""Tests for the send queue: the message must be queued synchronously.

The queue used to be filled with ``loop.call_soon_threadsafe`` from inside the event
loop, so the item only appeared on the *next* loop iteration. Two things depended on
that not being the case:

* ``setPanelBaud`` enqueues the baud change and then waits for the queue to drain. When
  the item was not there yet, the wait was skipped and the method reported success
  before the panel had been told anything.
* the ``find()`` deduplication could not see a message that was already waiting.

These tests run without Home Assistant (the protocol layer has no HA imports).
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

VISONIC_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "visonic_alarm_ng"
if str(VISONIC_DIR) not in sys.path:
    sys.path.append(str(VISONIC_DIR))

from protocol.const import AlPanelMode  # noqa: E402
from protocol.enums import MessagePriority, Send  # noqa: E402
from protocol.visonic import VisonicProtocol, pmSendMsg  # noqa: E402


class FakeTransport:
    """Minimal transport that records what is written."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    def close(self) -> None:
        pass

    def is_closing(self) -> bool:
        return False

    def get_protocol(self) -> None:
        return None


class TestSendQueue(unittest.IsolatedAsyncioTestCase):
    """The queue is part of the protocol contract, not an implementation detail."""

    async def asyncSetUp(self) -> None:
        self.transport = FakeTransport()
        self.proto = VisonicProtocol(
            panelConfig={}, panel_id=0, loop=asyncio.get_running_loop()
        )
        self.proto.transport = self.transport
        self.proto.firstCmdSent = True
        self.proto.PanelMode = AlPanelMode.POWERLINK

    async def test_message_is_queued_without_yielding(self) -> None:
        """No await in between: the item must already be in the queue."""
        self.assertTrue(self.proto.is_send_queue_empty())

        self.proto._add_message_to_send_queue(Send.STOP)  # noqa: SLF001

        # No ``await`` on purpose: this is what broke setPanelBaud.
        self.assertEqual(self.proto.SendQueue.qsize(), 1)
        self.assertFalse(self.proto.is_send_queue_empty())

    async def test_priority_is_respected(self) -> None:
        """A lower number is a higher priority, whatever the insertion order."""
        self.proto._add_message_to_send_queue(Send.STOP, priority=MessagePriority.NORMAL)  # noqa: SLF001
        self.proto._add_message_to_send_queue(Send.EXIT, priority=MessagePriority.IMMEDIATE)  # noqa: SLF001

        head_priority, head = self.proto.SendQueue.peek_nowait()
        self.assertEqual(head_priority, int(MessagePriority.IMMEDIATE))
        self.assertIs(head.command, pmSendMsg[Send.EXIT])

    async def test_set_panel_baud_only_succeeds_after_the_frame_was_sent(self) -> None:
        """The regression this fix is about: success must mean "already written"."""
        self.proto.PowerMaster = True
        self.proto.PanelMode = AlPanelMode.POWERLINK
        self.proto._start_despatcher()  # noqa: SLF001
        try:
            status = await self.proto.setPanelBaud(38400)
        finally:
            self.proto.suspendAllOperations = True
            if self.proto.despatcherTask is not None:
                self.proto.despatcherTask.cancel()
                await asyncio.gather(self.proto.despatcherTask, return_exceptions=True)
                self.proto.despatcherTask = None

        self.assertIsNotNone(status)
        # The baud command must be on the wire before the call returned.
        self.assertTrue(self.transport.writes, "no frame was written before returning")
        self.assertTrue(
            any(frame[1] == 0xB0 for frame in self.transport.writes),
            f"the PM_SETBAUD frame is not in {[f.hex(' ') for f in self.transport.writes]}",
        )


if __name__ == "__main__":
    unittest.main()
