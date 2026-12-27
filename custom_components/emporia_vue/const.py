from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "emporia_vue"
# The hostname that Home Assistant gives the app from the hassio-apps repository
DEFAULT_WS_URL = "ws://a06ed963-emporia-vue-ws:8080/ws"
CONF_API_TOKEN = "api_token"

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]

# Dispatcher signal for push updates
SIGNAL_SNAPSHOT_UPDATE = f"{DOMAIN}_snapshot_update"
