"""Micro-benchmark: RX throughput of the protocol layer.

Not a unit test (``unittest discover`` only picks up ``test*.py``).  Run it twice,
once against the original tree and once against the refactored one::

    python tests/bench_protocol_rx.py <path-to-custom_components/visonic_alarm_ng> [iterations]

It reports the time spent in the byte-stream decoding path (``data_received``),
which is the hot path that runs for every byte the panel (or the proxy) sends.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path


def _crc(data: bytes) -> int:
    checksum = 0xFF - (sum(data) % 0xFF)
    return 0x00 if checksum == 0xFF else checksum


def frame(msg_type: int, data: bytes = b"") -> bytes:
    body = bytes([msg_type]) + data
    return bytes([0x0D]) + body + bytes([_crc(body)]) + bytes([0x0A])


def build_stream() -> bytes:
    """A representative burst: control PDUs, A5/A7 status, AB keepalives."""
    parts = [
        frame(0x3C, bytes([0x00, 0x00, 0x00, 0x00, 0x3F, 0x08, 0x00, 0x00, 0x00, 0x00])),
        frame(0xA3, bytes([0x01, 0x01]) + bytes(9)),
        frame(0xA6, bytes([0x01, 0x01]) + bytes([0x1E] * 9)),
    ]
    # Steady-state traffic: a burst of status updates and keepalives.
    for i in range(40):
        parts.append(frame(0xA5, bytes([i & 0xFF, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])))
        parts.append(frame(0xAB, bytes([0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x43])))
        parts.append(frame(0x02))
    return b"".join(parts)


async def run(root: str, iterations: int, level: int) -> tuple[float, int]:
    sys.path.insert(0, root)
    from protocol.const import AlPanelMode  # noqa: PLC0415
    from protocol.visonic import VisonicProtocol  # noqa: PLC0415

    logging.getLogger("protocol.visonic").setLevel(level)
    logging.getLogger("protocol.helper").setLevel(level)

    stream = build_stream()
    samples: list[float] = []
    for _ in range(iterations):
        proto = VisonicProtocol(panelConfig={}, panel_id=0, loop=asyncio.get_running_loop())
        proto.transport = None
        proto.firstCmdSent = True
        proto.PanelMode = AlPanelMode.STANDARD_PLUS
        start = time.perf_counter()
        proto.data_received(stream)
        samples.append(time.perf_counter() - start)
        # Keep the send queue from growing across iterations.
        proto.SendQueue._queue.clear()  # noqa: SLF001

    total_bytes = len(stream) * iterations
    total_time = sum(samples)
    sys.path.remove(root)
    return total_bytes / total_time, len(stream)


async def main() -> None:
    root = sys.argv[1]
    iterations = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    # Never let a broken path silently benchmark the wrong tree.
    path = Path(root).resolve()
    if not (path / "protocol" / "visonic.py").exists():
        raise SystemExit(f"not a visonic component dir: {path}")

    logging.getLogger().setLevel(logging.CRITICAL)
    for level, name in ((logging.WARNING, "WARNING"), (logging.DEBUG, "DEBUG")):
        bytes_per_s, stream_len = await run(str(path), iterations, level)
        label = f"{path.parent.name}/{path.name}"
        print(
            f"{label:>45}  level={name:<7} stream={stream_len:>5}B  "
            f"{bytes_per_s / 1e6:8.3f} MB/s  ({bytes_per_s / stream_len:,.0f} streams/s)"
        )


if __name__ == "__main__":
    asyncio.run(main())
