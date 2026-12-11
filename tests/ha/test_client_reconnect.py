"""Home Assistant level tests for VisonicClient reconnection lifecycle."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.visonic_alarm_ng.const import (
    CONF_DEVICE_TYPE,
    CONF_PANEL_NUMBER,
    CONF_RETRY_CONNECTION_COUNT,
    CONF_RETRY_CONNECTION_DELAY,
    DEVICE_TYPE_ETHERNET,
)
from custom_components.visonic_alarm_ng.core.client import VisonicClient
from custom_components.visonic_alarm_ng.protocol.const import AlTerminationType


def _make_client(total_attempts: int = 1, retry_delay: float = 5.0) -> VisonicClient:
    loop = asyncio.get_running_loop()
    hass = SimpleNamespace(
        loop=loop,
        config=SimpleNamespace(language="en"),
        bus=SimpleNamespace(
            fire=MagicMock(),
            async_fire=MagicMock(),
            async_listen_once=MagicMock(return_value=lambda: None),
        ),
        config_entries=SimpleNamespace(async_update_entry=MagicMock()),
        async_create_task=lambda coro: loop.create_task(coro),
    )
    entry = SimpleNamespace(
        entry_id="test_entry",
        options={},
        data={},
        runtime_data=SimpleNamespace(alarm_entity=object(), dispatchers={}),
        async_on_unload=MagicMock(),
    )
    config = {
        CONF_DEVICE_TYPE: DEVICE_TYPE_ETHERNET,
        CONF_PANEL_NUMBER: 0,
        CONF_RETRY_CONNECTION_COUNT: total_attempts,
        CONF_RETRY_CONNECTION_DELAY: retry_delay,
    }
    client = VisonicClient(hass, 0, config, entry)
    client.totalAttempts = total_attempts
    client.delayBetweenAttempts = retry_delay
    client.createNotification = MagicMock()
    return client


async def test_reconnect_preserves_retry_settings_and_recovers_after_proxy_outage() -> None:
    """Losing connection to proxy/panel must keep retrying until proxy recovers."""
    client = _make_client(total_attempts=1, retry_delay=5.0)
    client.SystemStarted = True
    client.visonicProtocol = MagicMock(isrunning=True)

    attempts = 0

    async def fake_connect_comms() -> bool:
        nonlocal attempts
        attempts += 1
        return attempts >= 4

    real_sleep = asyncio.sleep

    async def fast_sleep(_delay: float) -> None:
        await real_sleep(0)

    with (
        patch.object(client, "_async_connect_comms", side_effect=fake_connect_comms),
        patch.object(client, "_stopCommsTask", new=AsyncMock()),
        patch("custom_components.visonic_alarm_ng.core.client.asyncio.sleep", side_effect=fast_sleep),
    ):
        did_something = await client.async_reconnect_and_restart(
            force_reconnect=False, allow_comms=True, allow_restart=True
        )
        assert did_something is True
        assert client.doingRestart is not None
        await client.doingRestart

    assert attempts >= 4
    assert client.SystemStarted is True
    assert client.totalAttempts == 1
    assert client.delayBetweenAttempts == 5.0
    assert client.doingRestart is None
    client.createNotification.assert_called_once()


async def test_onproblem_triggers_full_restart_not_comms_only() -> None:
    """onProblem is called after shutdownOperation, so it must do a full restart with a new VisonicProtocol."""
    client = _make_client(total_attempts=1, retry_delay=5.0)
    client.SystemStarted = True
    stopped_protocol = MagicMock(isrunning=False)
    stopped_protocol.isSirenActive.return_value = (False, None)
    client.visonicProtocol = stopped_protocol

    with (
        patch.object(client, "_async_connect_comms", new=AsyncMock(return_value=True)),
        patch.object(client, "_stopCommsTask", new=AsyncMock()),
    ):
        client.onProblem(AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED)
        for _ in range(10):
            await asyncio.sleep(0)
            if client.doingRestart is None and client.visonicProtocol is not stopped_protocol:
                break
        if client.doingRestart is not None:
            await client.doingRestart

    assert client.SystemStarted is True
    assert client.visonicProtocol is not None
    assert client.visonicProtocol is not stopped_protocol


async def test_unload_stops_background_reconnect_loop() -> None:
    """Unloading the integration must cancel an active reconnect loop even when SystemStarted is False."""
    client = _make_client(total_attempts=1, retry_delay=5.0)
    client.SystemStarted = False

    real_sleep = asyncio.sleep

    async def yielding_sleep(_delay: float) -> None:
        await real_sleep(0.01)

    with (
        patch.object(client, "_async_connect_comms", new=AsyncMock(return_value=False)),
        patch.object(client, "_stopCommsTask", new=AsyncMock()),
        patch("custom_components.visonic_alarm_ng.core.client.asyncio.sleep", side_effect=yielding_sleep),
    ):
        await client.async_reconnect_and_restart(
            force_reconnect=False, allow_comms=False, allow_restart=True
        )
        assert client.doingRestart is not None
        await real_sleep(0.02)

        await client.async_panel_stop(killRestart=True, unloading=True)

    assert client._unloading is True
    assert client.doingRestart is None
    assert client.SystemStarted is False
