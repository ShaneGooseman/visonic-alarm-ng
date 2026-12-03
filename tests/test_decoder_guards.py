"""Guards for the zone-name and zone-type decoders.

``_handle_msgtypeA3`` and ``_handle_msgtypeA6`` compute
``offset = 8 * (sequence - 1)``. A frame with a valid checksum but a zero sequence
byte produced ``offset = -8`` and raised ``IndexError`` inside the handler. The
exception is swallowed by ``data_received`` (which logs it and drops the packet),
so the failure was invisible except as a lost update.

``_handle_received_byte`` is called directly here on purpose: the exception has to
surface in the test instead of being logged and ignored.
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
from protocol.enums import PanelSetting  # noqa: E402
from protocol.visonic import VisonicProtocol  # noqa: E402

HEADER = 0x0D
FOOTER = 0x0A


def _crc(data: bytes) -> int:
    checksum = 0xFF - (sum(data) % 0xFF)
    return 0x00 if checksum == 0xFF else checksum


def frame(msg_type: int, data: bytes = b"") -> bytes:
    """Build a complete, checksum-valid PDU."""
    body = bytes([msg_type]) + data
    return bytes([HEADER]) + body + bytes([_crc(body)]) + bytes([FOOTER])


class TestZoneDecoderGuards(unittest.IsolatedAsyncioTestCase):
    """A malformed (but checksum-valid) A3/A6 must be ignored, not raise."""

    async def asyncSetUp(self) -> None:
        self.proto = VisonicProtocol(
            panelConfig={}, panel_id=0, loop=asyncio.get_running_loop()
        )
        self.proto.transport = None
        self.proto.firstCmdSent = True
        # Both handlers bail out in other modes, so use one where they run.
        self.proto.PanelMode = AlPanelMode.POWERLINK
        self.proto.onPanelChange(lambda *_args: None)

    def _feed(self, pdu: bytes) -> None:
        for byte in pdu:
            self.proto._handle_received_byte(byte)  # noqa: SLF001

    def test_zone_names_with_zero_sequence_is_ignored(self) -> None:
        """A3 with sequence 0 used to raise IndexError and corrupt nothing else."""
        before = bytes(self.proto.PanelSettings[PanelSetting.ZoneNames])
        self._feed(frame(0xA3, bytes([0x01, 0x00]) + bytes([0x05] * 9)))
        self.assertEqual(bytes(self.proto.PanelSettings[PanelSetting.ZoneNames]), before)

    def test_zone_types_with_zero_sequence_is_ignored(self) -> None:
        """Same for A6."""
        before = bytes(self.proto.PanelSettings[PanelSetting.ZoneTypes])
        self._feed(frame(0xA6, bytes([0x01, 0x00]) + bytes([0x1E] * 9)))
        self.assertEqual(bytes(self.proto.PanelSettings[PanelSetting.ZoneTypes]), before)

    def test_zone_names_with_truncated_payload_is_ignored(self) -> None:
        """A payload shorter than the 10 bytes the handler indexes is rejected."""
        before = bytes(self.proto.PanelSettings[PanelSetting.ZoneNames])
        self._feed(frame(0xA3, bytes([0x01, 0x01])))
        self.assertEqual(bytes(self.proto.PanelSettings[PanelSetting.ZoneNames]), before)

    def test_zone_types_with_truncated_payload_is_ignored(self) -> None:
        """Same for A6."""
        before = bytes(self.proto.PanelSettings[PanelSetting.ZoneTypes])
        self._feed(frame(0xA6, bytes([0x01, 0x01])))
        self.assertEqual(bytes(self.proto.PanelSettings[PanelSetting.ZoneTypes]), before)

    def test_valid_zone_names_are_still_stored(self) -> None:
        """The guard must not block well formed frames."""
        names = bytes([0x01, 0x01]) + bytes([0x05] * 9)
        self._feed(frame(0xA3, names))
        stored = bytes(self.proto.PanelSettings[PanelSetting.ZoneNames])
        self.assertGreaterEqual(len(stored), 8)
        # 0x05 & 0x1F is the per-character cell value the decoder stores.
        self.assertEqual(list(stored[:8]), [0x05] * 8)

    def test_valid_zone_types_are_still_stored(self) -> None:
        """The guard must not block well formed frames."""
        types = bytes([0x01, 0x01]) + bytes([0x1E] * 9)
        self._feed(frame(0xA6, types))
        stored = bytes(self.proto.PanelSettings[PanelSetting.ZoneTypes])
        self.assertGreaterEqual(len(stored), 8)
        # (0x1E - 0x1E) & 0x0F == 0
        self.assertEqual(list(stored[:8]), [0] * 8)


if __name__ == "__main__":
    unittest.main()
