"""Fixtures: a fake app that speaks the websocket protocol, and an entry for it."""

import sys
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

# Import this repository's custom_components before the one of the test plugin.
sys.path.insert(0, str(Path(__file__).parent.parent))
import custom_components  # noqa: E402, F401

from .fake_app import FakeApp  # noqa: E402


@pytest.fixture(scope="session")
def mock_bluetooth_adapters() -> None:
    """Replace the plugin's fixture, which needs a matching habluetooth."""


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Allow the heartbeat timer that aiohttp re-arms while it closes a websocket.

    It fires once, finds the websocket closed, and is gone.
    """
    return True


@pytest.fixture(autouse=True)
def setup_environment(
    enable_custom_integrations: None, socket_enabled: None
) -> Generator[None]:
    """Load the integration, allow local sockets, and reconnect quickly."""
    with (
        patch("custom_components.emporia_vue.api.RECONNECT_DELAY", 0.05),
        patch("custom_components.emporia_vue.api.AUTH_RETRY_DELAY", 0.05),
    ):
        yield


@pytest.fixture
async def app() -> AsyncGenerator[FakeApp]:
    fake = FakeApp()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
def entry(hass: HomeAssistant, app: FakeApp) -> MockConfigEntry:
    config_entry = MockConfigEntry(
        domain="emporia_vue",
        data={"ws_url": app.url, "username": "me@example.com", "password": "correct"},
    )
    config_entry.add_to_hass(hass)
    return config_entry
