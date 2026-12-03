"""Golden-frame harness for the sequencer (``ProtocolBase._sequencer``).

Why this exists
---------------
The sequencer is the state machine that drives the conversation with the panel: it
decides *when* to ask for panel details, the EPROM, the B0 data and the keep-alives,
and it is where the timing sensitive behaviour lives. Until now nothing exercised it:
the receive-side harness feeds ``_handle_received_byte`` directly and never starts the
state machine.

How it works
------------
``_sequencer`` is an endless loop that sleeps one second per iteration and reads the
wall clock through ``_getUTCTimeFunction``. This harness replaces both:

* a fake clock, advanced only by the sleeps the code itself asks for;
* ``asyncio.sleep`` is patched to advance that clock and yield, so a virtual hour
  costs milliseconds and the run is reproducible;
* every frame the code writes ends up in ``FakeTransport.writes``, which is the
  contract with the panel (or with ``visonic_proxy``).

The snapshot therefore records the *conversation* (frames in order), the events the
sequencer raises and the state it ends in. A change to the timing of the state machine
shows up as a different snapshot.

Refresh deliberately with::

    UPDATE_GOLDEN=1 python -m unittest tests.test_sequencer_golden -v
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

VISONIC_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "visonic_alarm_ng"
if str(VISONIC_DIR) not in sys.path:
    sys.path.append(str(VISONIC_DIR))

from protocol.const import AlTerminationType  # noqa: E402
from protocol.visonic import VisonicProtocol  # noqa: E402

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

# Virtual seconds to run the sequencer for before stopping it. With no panel data the
# state machine gives up after NO_RECEIVE_DATA_TIMEOUT (30) iterations and reports the
# problem, which is a natural end for the scenario below.
MAX_VIRTUAL_SECONDS = 120


class FakeClock:
    """Wall clock the code sees, advanced only when it sleeps."""

    def __init__(self) -> None:
        self.offset = 0.0
        self.consumed: list[float] = []

    def advance(self, seconds: float) -> None:
        self.offset += seconds
        self.consumed.append(seconds)

    def utc(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(seconds=self.offset)

    def local(self) -> datetime:
        return datetime.now(timezone.utc).astimezone() + timedelta(seconds=self.offset)


class FakeTransport:
    """Capture what the integration would send to the panel."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    def close(self) -> None:
        self.closed = True

    def is_closing(self) -> bool:
        return self.closed

    def get_protocol(self) -> None:
        return None


def _norm(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _norm(v) for k, v in sorted(value.items(), key=lambda i: str(i[0]))}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_norm(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, bytes):
        return value.hex(" ")
    return value


class TestSequencerGolden(unittest.IsolatedAsyncioTestCase):
    """Lock the sequencer's behaviour for a fixed set of conditions."""

    async def asyncSetUp(self) -> None:
        self.transport = FakeTransport()
        self.clock = FakeClock()
        self.events: list[list[Any]] = []
        self.problems: list[str] = []

        self.proto = VisonicProtocol(
            panelConfig={}, panel_id=0, loop=asyncio.get_running_loop()
        )
        self.proto.transport = self.transport
        self.proto.firstCmdSent = True
        # Deterministic clock: the sequencer reads time only through these two.
        self.proto._getUTCTimeFunction = self.clock.utc  # noqa: SLF001
        self.proto._getTimeFunction = self.clock.local  # noqa: SLF001
        self.proto.onPanelChange(self._on_event)
        self.proto.onProblem(self._on_problem)

    def _on_event(self, event_id: Any, payload: Any) -> None:
        self.events.append([getattr(event_id, "name", str(event_id)), _norm(payload)])

    def _on_problem(self, termination: AlTerminationType) -> None:
        self.problems.append(getattr(termination, "name", str(termination)))

    async def _run_sequencer(self, max_steps: int = 4000) -> None:
        """Run the state machine on a virtual clock until it suspends itself."""
        real_sleep = asyncio.sleep
        clock = self.clock
        callbacks_run = 0

        async def _virtual_sleep(delay, *args, **kwargs):
            nonlocal callbacks_run
            if delay:
                clock.advance(float(delay))
            callbacks_run += 1
            # Yield to let the other task (the dispatcher) run, without real waiting.
            await real_sleep(0)

        asyncio.sleep = _virtual_sleep  # type: ignore[assignment]
        task = asyncio.get_running_loop().create_task(self.proto._sequencer())  # noqa: SLF001
        try:
            for _ in range(max_steps):
                if task.done() or clock.offset > MAX_VIRTUAL_SECONDS:
                    break
                await real_sleep(0)
                if callbacks_run > max_steps:
                    break
        finally:
            self.proto.suspendAllOperations = True
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.proto.despatcherTask is not None:
                self.proto.despatcherTask.cancel()
                await asyncio.gather(self.proto.despatcherTask, return_exceptions=True)
                self.proto.despatcherTask = None
            asyncio.sleep = real_sleep  # type: ignore[assignment]

    def _state(self) -> dict[str, Any]:
        return {
            "panel_mode": self.proto.PanelMode.name,
            "power_master": self.proto.PowerMaster,
            "partitions": sorted(self.proto.getPartitionsInUse() or []),
            "download_counter": self.proto.DownloadCounter,
            "watchdog_counter": self.proto.watchdog_counter,
            "suspended": self.proto.suspendAllOperations,
            "send_queue": self.proto.SendQueue.qsize(),
        }

    async def test_no_panel_data_gives_up_and_reports_it(self) -> None:
        """Without any reply the state machine must time out and report the problem."""
        await self._run_sequencer()

        snapshot = {
            "frames": [frame.hex(" ") for frame in self.transport.writes],
            "problems": self.problems,
            "events": self.events,
            "state": self._state(),
            "virtual_seconds": round(self.clock.offset, 2),
        }
        self._assert_golden("sequencer_no_data.json", snapshot)

    async def test_the_bridge_probe_reaches_the_wire(self) -> None:
        """The first state probes the PowerLink bridge and the probe must be sent.

        This is a regression test for a real message loss: while the queue was filled
        with ``loop.call_soon_threadsafe`` the ``E1 01 00 43`` probe of the
        ``LookForPowerlinkBridge`` state never made it to the transport, because
        ``_reset_global_variables`` replaces the queue object and the message landed
        afterwards. With the queue filled synchronously the dispatcher, which is
        already waiting on ``get()``, sends it during the following ``await``.
        """
        await self._run_sequencer()

        bridge_probes = [frame for frame in self.transport.writes if frame[:2] == b"\x0d\xe1"]
        self.assertTrue(
            bridge_probes,
            f"no PL_BRIDGE frame was written: {[f.hex(' ') for f in self.transport.writes]}",
        )
        # E1 <command> <param> 43, and the first command of the state is "get status".
        self.assertEqual(bridge_probes[0][1:4], b"\xe1\x01\x00")

    def _assert_golden(self, name: str, snapshot: Any) -> None:
        GOLDEN_DIR.mkdir(exist_ok=True)
        path = GOLDEN_DIR / name
        text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
        if os.environ.get("UPDATE_GOLDEN") == "1" or not path.exists():
            path.write_text(text, encoding="utf-8", newline="\n")
            return
        stored = path.read_text(encoding="utf-8")
        if stored != text:
            (GOLDEN_DIR / f"{name}.actual").write_text(text, encoding="utf-8", newline="\n")
            self.fail(
                f"Golden snapshot changed: {name}\n"
                f"  stored: {path}\n"
                f"  actual: {GOLDEN_DIR / (name + '.actual')}\n"
                "Review the diff; if the change is intended set UPDATE_GOLDEN=1."
            )


if __name__ == "__main__":
    unittest.main()
