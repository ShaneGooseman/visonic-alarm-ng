"""Regression tests for P4 fixes (truncated packets, EPROM bounds, peek_nowait, reconfigure translations)."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

VISONIC_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "visonic_alarm_ng"
if str(VISONIC_DIR) not in sys.path:
    sys.path.append(str(VISONIC_DIR))

from protocol import eprom as pyeprom  # noqa: E402
from protocol import helper as pyhelper  # noqa: E402
from protocol import visonic as pyvisonic  # noqa: E402


class TestProtocolP4(unittest.TestCase):
    """P4 regression tests for packet bounds, EPROM validation and queue peek."""

    def test_truncated_packets_do_not_raise_index_error(self) -> None:
        """MED-12: Message handlers must safely ignore truncated packets."""
        proto = object.__new__(pyvisonic.VisonicProtocol)
        proto._handle_msgtype25(bytearray(b"\x01"))
        proto._handle_msgtype3C(bytearray(b"\x01\x02"))
        proto._handle_msgtypeA0(bytearray(b"\x01\x02"))
        proto._handle_msgtypeA5(bytearray(b"\x01\x02"))
        proto._handle_msgtypeA7(bytearray(b"\x01\x02"))
        self.assertFalse(proto._handle_msgtypeAB(bytearray()))
        proto._handle_msgtypeE0(bytearray(b"\x01\x02"))
        self.assertFalse(proto._handle_msgtypeF4(bytearray(b"\x03")))

    def test_eprom_save_rejects_out_of_range_page_and_index(self) -> None:
        """MED-12: EPROMManager.saveEPROMSettings must ignore invalid page/index values."""
        mgr = pyeprom.EPROMManager()
        mgr.saveEPROMSettings(-1, 0, bytearray(b"\x01\x02"))
        mgr.saveEPROMSettings(300, 0, bytearray(b"\x01\x02"))
        mgr.saveEPROMSettings(1, -5, bytearray(b"\x01\x02"))
        mgr.saveEPROMSettings(1, 256, bytearray(b"\x01\x02"))
        self.assertEqual(mgr.pmRawSettings, {})

    def test_priority_queue_peek_nowait_raises_queue_empty(self) -> None:
        """LOW-02: PriorityQueueWithPeek.peek_nowait must raise asyncio.QueueEmpty when empty."""
        q = pyvisonic.PriorityQueueWithPeek()
        with self.assertRaises(asyncio.QueueEmpty):
            q.peek_nowait()

    def test_translations_contain_reconfigure_step(self) -> None:
        """INFO-02: All translation files must define config.step.reconfigure."""
        trans_dir = VISONIC_DIR / "translations"
        for file_path in sorted(trans_dir.glob("*.json")):
            data = json.loads(file_path.read_text(encoding="utf-8"))
            self.assertIn(
                "reconfigure",
                data["config"]["step"],
                f"Missing config.step.reconfigure in {file_path.name}",
            )

    def test_image_record_completes_on_short_packet_with_complete_jpeg(self) -> None:
        """Complete JPEG terminated by FFD9 on a short packet (<192B) finishes before declared size."""
        mgr = pyhelper.AlImageManager()
        mgr.create(2, 10)
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xBD, image_id=7, size=500, sequence=0x00, lastimage=False, totalimages=10))
        chunk1 = bytearray(b"\xff\xd8" + b"\x11" * 190)
        chunk2 = bytearray(b"\x22" * 100 + b"\xff\xd9")
        self.assertTrue(mgr.addData(chunk1, 0x10))
        self.assertFalse(mgr.isImageComplete())
        self.assertTrue(mgr.addData(chunk2, 0x20))
        self.assertTrue(mgr.isImageComplete())
        _, _, _, _, buf, _ = mgr.getLastImageRecord()
        self.assertEqual(len(buf), 294)
        self.assertTrue(buf.startswith(b"\xff\xd8"))
        self.assertTrue(buf.endswith(b"\xff\xd9"))

    def test_image_record_stays_ongoing_on_short_packet_without_eoi(self) -> None:
        """Short packet without FFD9 end-of-image marker must not falsely complete the transfer."""
        mgr = pyhelper.AlImageManager()
        mgr.create(2, 10)
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xBD, image_id=7, size=500, sequence=0x00, lastimage=False, totalimages=10))
        chunk1 = bytearray(b"\xff\xd8" + b"\x11" * 190)
        chunk2 = bytearray(b"\x22" * 102)
        self.assertTrue(mgr.addData(chunk1, 0x10))
        self.assertTrue(mgr.addData(chunk2, 0x20))
        self.assertFalse(mgr.isImageComplete())

    def test_terminate_image_logs_buffer_diagnostics(self) -> None:
        """Terminating an incomplete image logs head/tail bytes and JPEG markers."""
        mgr = pyhelper.AlImageManager()
        mgr.create(3, 10)
        self.assertTrue(mgr.setCurrent(zone=3, unique_id=0x0C, image_id=8, size=3292, sequence=0x30, lastimage=False, totalimages=10))
        self.assertTrue(mgr.addData(bytearray(b"\xff\xd8" + b"\x11" * 190), 0x40))
        with self.assertLogs(pyhelper.log, level="DEBUG") as cm:
            mgr.terminateImage()
        self.assertTrue(any("Incomplete image terminated" in line and "soi=True" in line for line in cm.output))

    def test_client_version_matches_manifest(self) -> None:
        """CLIENT_VERSION in core/client.py must be loaded dynamically from manifest.json."""
        client_src = (VISONIC_DIR / "core" / "client.py").read_text(encoding="utf-8")
        self.assertIn("CLIENT_VERSION = _load_client_version()", client_src)
        manifest = json.loads((VISONIC_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

    def test_image_record_repairs_truncated_standard_dht(self) -> None:
        """Missing 192-byte middle of FF C4 01 A2 DHT is reinserted so SOF0 dimensions parse."""
        dht_body = pyhelper._STD_JPEG_DHT_BODY
        truncated_dht = b"\xff\xc4\x01\xa2" + dht_body[:114] + dht_body[-110:]
        sof0 = b"\xff\xc0\x00\x0b\x08\x00\xf0\x01\x40\x01\x00\x11\x00"
        sos_eoi = b"\xff\xda\x00\x08\x01\x00\x00\x00\x3f\x00\xaa\xbb\xff\xd9"
        payload = b"\xff\xd8" + truncated_dht + sof0 + sos_eoi

        mgr = pyhelper.AlImageManager()
        mgr.create(2, 10)
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xC1, image_id=1, size=1000, sequence=0x20, lastimage=False, totalimages=10))
        self.assertTrue(mgr.addData(bytearray(payload[:192]), 0x30))
        self.assertTrue(mgr.addData(bytearray(payload[192:]), 0x40))
        self.assertTrue(mgr.isImageComplete())

        _, _, _, _, buf, _ = mgr.getLastImageRecord()
        self.assertEqual(len(buf), len(payload) + 192)
        self.assertEqual(pyvisonic.PacketHandling._get_jpeg_dimensions(buf), (320, 240))

    def test_image_manager_merges_chunks_across_retries(self) -> None:
        """Partial chunks from a terminated attempt are merged into the next retry."""
        c0 = b"\xff\xd8" + b"\x00" * 190
        c1 = b"\x11" * 192
        c2 = b"\x22" * 192
        c3 = b"\x33" * 192
        c4 = b"\x44" * 50 + b"\xff\xd9"

        mgr = pyhelper.AlImageManager()
        mgr.create(2, 10)

        # Attempt 1: receives c0, c1, c3, then times out / terminates
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xC1, image_id=2, size=820, sequence=0x00, lastimage=False, totalimages=10))
        for seq, c in zip((0x10, 0x20, 0x30), (c0, c1, c3), strict=True):
            self.assertTrue(mgr.addData(bytearray(c), seq))
        mgr.terminateImage()

        # Attempt 2: receives c0, c2, c3, c4 (short EOI) -> merges c1 from attempt 1
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xC1, image_id=2, size=820, sequence=0x40, lastimage=False, totalimages=10))
        for seq, c in zip((0x50, 0x60, 0x70, 0x80), (c0, c2, c3, c4), strict=True):
            self.assertTrue(mgr.addData(bytearray(c), seq))
        self.assertTrue(mgr.isImageComplete())

        _, _, _, _, buf, _ = mgr.getLastImageRecord()
        self.assertEqual(bytes(buf), c0 + c1 + c2 + c3 + c4)
        self.assertEqual(mgr.getLastImageQuality(), (820, 2))

    def test_build_f4_command_crc16(self) -> None:
        """_build_f4_command computes little-endian CRC-16-CCITT matching PowerLink captures."""
        self.assertEqual(
            pyvisonic.PacketHandling._build_f4_command([0xF4, 0x10, 0x00, 0x01, 0x04, 0x00, 0x55, 0x1E, 0x01]),
            bytearray.fromhex("0d f4 10 00 01 04 00 55 1e 01 f7 fc 0a"),
        )
        self.assertEqual(
            pyvisonic.PacketHandling._build_f4_command([0xF4, 0x10, 0x00, 0x01, 0x04, 0x00, 0x55, 0x33, 0x00]),
            bytearray.fromhex("0d f4 10 00 01 04 00 55 33 00 6c 9c 0a"),
        )
        self.assertEqual(
            pyvisonic.PacketHandling._build_f4_command([0xF4, 0x07, 0x00, 0x01, 0x04, 0x55, 0x1E, 0x01, 0x00]),
            bytearray.fromhex("0d f4 07 00 01 04 55 1e 01 00 15 21 0a"),
        )

    def test_terminate_if_exceeded_timeout_preserves_chunks(self) -> None:
        """Stalled F4 image terminates after timeout and keeps partial chunks for retry."""
        mgr = pyhelper.AlImageManager()
        mgr.create(2, 11)
        self.assertTrue(mgr.setCurrent(zone=2, unique_id=0xC3, image_id=2, size=5020, sequence=0x00, lastimage=False, totalimages=10))
        self.assertTrue(mgr.addData(bytearray(b"\xff\xd8" + b"\x11" * 190), 0x10))
        img = mgr._current_image()
        self.assertIsNotNone(img)
        img.last = img.last - pyhelper.timedelta(seconds=11)
        mgr.terminateIfExceededTimeout(10)
        self.assertFalse(mgr.hasStartedSequence())
        self.assertIn((0xC3, 2, 5020), mgr.ImageZone[2].retry_chunks)

    def test_save_camera_burst_frame_writes_all_images(self) -> None:
        """Each Camera PIR burst frame is saved individually under visonic/zone_<id>_<loc>/<burst>/."""
        import importlib.util
        import tempfile

        spec = importlib.util.spec_from_file_location(
            "camera_media",
            VISONIC_DIR / "core" / "camera_media.py",
        )
        assert spec is not None and spec.loader is not None
        camera_media = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(camera_media)

        with tempfile.TemporaryDirectory() as tmpdir:
            for idx in (1, 2, 3):
                burst_dir = camera_media.save_camera_burst_frame(
                    media_root=tmpdir,
                    zone=3,
                    location=("upstairs", "Rellano"),
                    image_id=idx,
                    jpg_data=b"\xff\xd8" + bytes([idx]) * 10 + b"\xff\xd9",
                    burst_stamp="20261203_214758",
                )
            self.assertEqual(burst_dir.name, "20261203_214758")
            self.assertEqual(burst_dir.parent.name, "zone_03_upstairs")
            for idx in (1, 2, 3):
                f = burst_dir / f"img_{idx:02d}.jpg"
                self.assertTrue(f.exists())
                self.assertEqual(f.read_bytes(), b"\xff\xd8" + bytes([idx]) * 10 + b"\xff\xd9")

    def test_build_usr_sync_baudrate_packets(self) -> None:
        """build_usr_sync_baudrate matches USR-TCP232 Similar RFC2217 8-byte format."""
        import importlib.util
        import sys
        from unittest.mock import MagicMock, patch

        spec = importlib.util.spec_from_file_location(
            "visonic_pkg.core.transport",
            VISONIC_DIR / "core" / "transport.py",
        )
        assert spec is not None and spec.loader is not None
        transport_mod = importlib.util.module_from_spec(spec)
        transport_mod.__package__ = "visonic_pkg.core"
        with patch.dict(
            sys.modules,
            {
                "serialx": MagicMock(),
                "homeassistant": MagicMock(),
                "homeassistant.core": MagicMock(),
                "visonic_pkg": MagicMock(),
                "visonic_pkg.core": MagicMock(),
                "visonic_pkg.protocol": MagicMock(),
                "visonic_pkg.protocol.visonic": MagicMock(),
            },
        ):
            spec.loader.exec_module(transport_mod)

        self.assertEqual(transport_mod.build_usr_sync_baudrate(9600), bytes.fromhex("55 aa 55 00 25 80 03 a8"))
        self.assertEqual(transport_mod.build_usr_sync_baudrate(38400), bytes.fromhex("55 aa 55 00 96 00 03 99"))
        self.assertEqual(transport_mod.build_usr_sync_baudrate(115200), bytes.fromhex("55 aa 55 01 c2 00 03 c6"))


if __name__ == "__main__":
    unittest.main()
