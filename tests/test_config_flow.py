"""Tests of the config flow."""

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant

from .fake_app import FakeApp


async def submit(hass: HomeAssistant, url: str, password: str) -> dict:
    flow = await hass.config_entries.flow.async_init(
        "emporia_vue", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {"ws_url": url, "username": "me@example.com", "password": password},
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
