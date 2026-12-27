"""Tests of the connection to the app and of the entities."""

import asyncio
import logging
from collections.abc import Callable
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry


from .fake_app import FakeApp, snapshot

PANEL = "sensor.panel_usage_1_min"
HVAC = "sensor.panel_hvac_usage_1_min"


async def wait_for(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def push(hass: HomeAssistant, app: FakeApp, message: dict) -> None:
    """Push a snapshot, and wait until it has been processed."""
    await app.push(message)
    state = hass.data["emporia_vue"]
    updates = [d["state"] for d in state.values()]
    await wait_for(
        lambda: all(
            s.last_update
            and s.last_update.isoformat()[:19] >= message["timestamp"][:19]
            for s in updates
        )
    )


def value(hass: HomeAssistant, entity_id: str) -> float:
    return float(hass.states.get(entity_id).state)


async def test_switch(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    (entity_id,) = hass.states.async_entity_ids("switch")
    for service in ("turn_on", "turn_off"):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id}, blocking=True
        )
    assert app.toggles == [True, False]


async def test_switch_fails_if_connection_drops(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    app.ignore_toggles = True
    (entity_id,) = hass.states.async_entity_ids("switch")
    call = hass.async_create_task(
        hass.services.async_call(
            "switch", "turn_on", {"entity_id": entity_id}, blocking=True
        )
    )
    await wait_for(lambda: bool(app.toggles))
    await app.drop_connections()
    with pytest.raises(HomeAssistantError, match="Lamp"):
        await call


async def test_switch_fails_if_emporia_refuses(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    app.toggle_error = "no confirmation from Emporia"
    (entity_id,) = hass.states.async_entity_ids("switch")
    with pytest.raises(HomeAssistantError, match="no confirmation"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": entity_id}, blocking=True
        )
    assert hass.states.get(entity_id).state == "off"


async def test_energy_from_day_usage(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    await push(
        hass,
        app,
        snapshot("2026-07-01T12:00:00Z", {"1,2,3": 0.02}, {"1,2,3": 5, "1": 3}),
    )
    await push(
        hass,
        app,
        snapshot("2026-07-01T12:05:00Z", {"1,2,3": 0.02}, {"1,2,3": 5.5, "1": 3.2}),
    )
    assert value(hass, PANEL) == 0.5
    assert value(hass, HVAC) == 0.2
    assert value(hass, "sensor.panel_power_1_min") == 1200


async def test_replayed_snapshot_is_counted_once(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    app.capabilities = ["push"]  # an app without usage_day
    await setup(hass, entry)
    await push(hass, app, snapshot("2026-07-01T12:00:00Z", {"1,2,3": 0.05}))
    await push(hass, app, snapshot("2026-07-01T12:01:00Z", {"1,2,3": 0.05}))
    assert value(hass, PANEL) == 0.05

    await app.drop_connections()
    await wait_for(lambda: app.logins == 2 and app.open_connections == 1)
    await push(hass, app, snapshot("2026-07-01T12:01:30Z", {"1,2,3": 0.05}))
    assert value(hass, PANEL) == 0.075  # 30 more seconds


async def test_failed_usage_call(
    hass: HomeAssistant,
    app: FakeApp,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup(hass, entry)
    await push(hass, app, snapshot("2026-07-01T12:00:00Z", {"1": 0.1}, {"1": 1}))
    await push(hass, app, snapshot("2026-07-01T12:01:00Z", None))
    await push(hass, app, snapshot("2026-07-01T12:02:00Z", {"1": 0.1}, {"1": 1.2}))
    assert value(hass, HVAC) == 0.2
    assert hass.states.get(HVAC).attributes["unit_of_measurement"] == "kWh"
    assert app.logins == 1
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_connection_closed_during_auth_does_not_block(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    app.close_during_auth = True
    await app.drop_connections()
    await wait_for(lambda: app.logins >= 3)  # would hang if the event loop is blocked
    app.close_during_auth = False
    await wait_for(lambda: app.open_connections == 1)


async def test_totals_survive_restart(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await setup(hass, entry)
    await push(hass, app, snapshot("2026-07-01T12:00:00Z", {"1": 0.1}, {"1": 1}))
    await push(hass, app, snapshot("2026-07-01T12:01:00Z", {"1": 0.1}, {"1": 1.5}))
    with patch("homeassistant.helpers.storage.Store.async_save") as save:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    assert save.await_args.args[0]["channel"] == {"1:1": 0.5}

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await push(hass, app, snapshot("2026-07-01T14:00:00Z", {"1": 0.1}, {"1": 4}))
    assert value(hass, HVAC) == 3  # including the 2.5 used in between


async def test_setup_retries_if_app_is_down(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    await app.stop()
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_retries_if_emporia_is_unavailable(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    app.auth_error = "unavailable"
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await wait_for(lambda: app.open_connections == 0)


async def test_password_is_not_logged(
    hass: HomeAssistant,
    app: FakeApp,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app.password = "hunter2"
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "password": "hunter2"}
    )
    with caplog.at_level(logging.DEBUG, "custom_components.emporia_vue"):
        await setup(hass, entry)
    assert "Connected: version=test" in caplog.text
    assert "hunter2" not in caplog.text


@pytest.mark.parametrize("while_running", [False, True])
async def test_rejected_password_starts_reauth(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry, while_running: bool
) -> None:
    if while_running:
        await setup(hass, entry)
    app.password = "changed"
    if while_running:
        await app.drop_connections()
        await wait_for(lambda: app.logins >= 3)
        await hass.async_block_till_done()
    else:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    (flow,) = hass.config_entries.flow.async_progress()
    configure = hass.config_entries.flow.async_configure
    result = await configure(flow["flow_id"], {"password": "wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await configure(flow["flow_id"], {"password": "changed"})
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "changed"
    assert entry.state is ConfigEntryState.LOADED
