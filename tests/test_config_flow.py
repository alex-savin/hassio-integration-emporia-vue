"""Tests of the config flow."""

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_app import FakeApp


async def submit(hass: HomeAssistant, url: str, password: str, **extra: str) -> dict:
    flow = await hass.config_entries.flow.async_init(
        "emporia_vue", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {"ws_url": url, "username": "me@example.com", "password": password, **extra},
    )
    await hass.async_block_till_done()
    return result


async def test_success(hass: HomeAssistant, app: FakeApp) -> None:
    result = await submit(hass, app.url, "correct")
    assert result["type"] == "create_entry"
    assert result["data"]["password"] == "correct"


async def test_wrong_password(hass: HomeAssistant, app: FakeApp) -> None:
    result = await submit(hass, app.url, "wrong")
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize("url", ["ws://127.0.0.1:1/ws", "not a url"])
async def test_cannot_connect(hass: HomeAssistant, app: FakeApp, url: str) -> None:
    result = await submit(hass, url, "correct")
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize("extra", [{}, {"api_token": "wrong"}])
async def test_wrong_token(
    hass: HomeAssistant, app: FakeApp, extra: dict[str, str]
) -> None:
    app.api_token = "secret"
    result = await submit(hass, app.url, "correct", **extra)
    assert result["errors"] == {"base": "invalid_api_token"}
    assert app.logins == 0


async def test_token(hass: HomeAssistant, app: FakeApp) -> None:
    app.api_token = "secret"
    result = await submit(hass, app.url, "correct", api_token="secret")
    assert result["type"] == "create_entry"
    assert result["data"]["api_token"] == "secret"
    (entry,) = hass.config_entries.async_entries("emporia_vue")
    assert entry.state is ConfigEntryState.LOADED


async def test_token_added_to_app_later(
    hass: HomeAssistant, app: FakeApp, entry: MockConfigEntry
) -> None:
    """A token that the app starts to require can be entered in the reauth form."""
    app.api_token = "secret"
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()

    user_input = {"password": "correct"}
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], user_input)
    assert result["errors"] == {"base": "invalid_api_token"}

    user_input["api_token"] = "secret"
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], user_input)
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["api_token"] == "secret"
