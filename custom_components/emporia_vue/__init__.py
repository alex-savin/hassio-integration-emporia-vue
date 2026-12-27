from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import aiohttp_client, config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import EmporiaClient, EmporiaAuthError, EmporiaError
from .const import (
    CONF_API_TOKEN,
    DEFAULT_WS_URL,
    DOMAIN,
    PLATFORMS,
    SIGNAL_SNAPSHOT_UPDATE,
)
from .energy import DaySample, count_day_usage, device_usage, usage_by_device

_LOGGER = logging.getLogger(__name__)

# The most time that one snapshot stands for if the app doesn't send usage_day
MAX_ELAPSED = timedelta(minutes=10)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Emporia Vue from a config entry."""
    data = entry.data
    ws_url: str = data.get("ws_url", DEFAULT_WS_URL)
    username: str = data["username"]
    password: str = data["password"]

    _LOGGER.debug(
        "setting up config entry %s (ws_url=%s)",
        entry.entry_id,
        ws_url,
    )

    session = aiohttp_client.async_get_clientsession(hass)
    client = EmporiaClient(
        session=session,
        ws_url=ws_url,
        username=username,
        password=password,
        api_token=data.get(CONF_API_TOKEN),
    )

    state = EmporiaState(hass, entry.entry_id, [], [], [])
    await state.restore_from_cache()

    @callback
    def on_snapshot(snapshot: dict[str, Any]) -> None:
        """Handle incoming push snapshot."""
        _process_snapshot(
            hass, entry.entry_id, state, snapshot, "usage_day" in client.capabilities
        )

    unsubscribe = client.register_snapshot_callback(on_snapshot)

    try:
        await client.async_connect()
        await client.start_listener()
        devices = await client.async_get_devices()
        state.time_zones = await hass.async_add_executor_job(_time_zones, devices)
    except EmporiaAuthError as err:
        await client.async_close()
        raise ConfigEntryAuthFailed(str(err)) from err
    except EmporiaError as err:
        await client.async_close()
        raise ConfigEntryNotReady(str(err)) from err
    except BaseException:
        await client.async_close()
        raise

    state.devices = devices
    state.device_ids = _device_ids_flat(devices)
    state.channel_keys = _channel_keys(devices)
    client.set_auth_failed_callback(lambda: entry.async_start_reauth(hass))

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "state": state,
        "unsubscribe_snapshot": unsubscribe,
        "entry_id": entry.entry_id,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Schedule periodic cache persistence
    async def periodic_persist():
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            await state.persist_to_cache()

    persist_task = asyncio.create_task(periodic_persist())
    hass.data[DOMAIN][entry.entry_id]["persist_task"] = persist_task

    # Entries aren't unloaded when Home Assistant stops.
    async def persist_on_stop(_event: Event) -> None:
        await state.persist_to_cache()

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, persist_on_stop)
    )

    return True


@callback
def _process_snapshot(
    hass: HomeAssistant,
    entry_id: str,
    state: EmporiaState,
    snapshot: dict[str, Any],
    has_day_usage: bool,
) -> None:
    """Process an incoming snapshot and update state."""
    timestamp = dt_util.parse_datetime(snapshot.get("timestamp") or "")
    if timestamp is None:
        timestamp = dt_util.utcnow()

    # The app sends its last snapshot again when a client reconnects.
    elapsed = timedelta(0)
    if state.last_update is not None:
        elapsed = timestamp - state.last_update
        if -MAX_ELAPSED < elapsed <= timedelta(0):
            return
    state.last_update = timestamp

    if devices := snapshot.get("devices"):
        state.devices = devices
        state.device_ids = _device_ids_flat(devices)
        state.channel_keys = _channel_keys(devices)

    usage = snapshot.get("usage") or {}
    if unit := (usage.get("deviceListUsages") or {}).get("energyUnit"):
        state.energy_unit = unit

    # The usage of the last minute gives the power.
    minute_usage = usage_by_device(usage)
    for gid, channels in minute_usage.items():
        for num, value in channels.items():
            state.channel_interval[f"{gid}:{num}"] = max(0.0, value)
        state.device_interval[gid] = max(0.0, device_usage(channels))

    if has_day_usage:
        state.count_day_usage(usage_by_device(snapshot.get("usage_day")), timestamp)
    else:
        state.count_minute_usage(minute_usage, elapsed)

    async_dispatcher_send(hass, f"{SIGNAL_SNAPSHOT_UPDATE}_{entry_id}")

    _LOGGER.debug(
        "Processed snapshot: %d devices, %d channels",
        len(state.device_totals),
        len(state.channel_totals),
    )


def _time_zones(devices: list[dict[str, Any]]) -> dict[int, ZoneInfo]:
    """Return the time zone per device GID. Reads files, so not in the event loop."""
    zones: dict[int, ZoneInfo] = {}

    def walk(items: list[dict[str, Any]]) -> None:
        for dev in items:
            name = (dev.get("locationProperties") or {}).get("timeZone")
            gid = dev.get("deviceGid")
            if name and gid is not None:
                try:
                    zones[int(gid)] = ZoneInfo(name)
                except (ZoneInfoNotFoundError, ValueError):
                    _LOGGER.debug("Unknown time zone %s of device %s", name, gid)
            walk(dev.get("devices") or [])

    walk(devices)
    return zones


class EmporiaState:
    """Shared state for Emporia Vue data."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        devices: list[dict[str, Any]],
        device_ids: list[int],
        channel_keys: list[str],
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.devices = devices
        self.device_ids = device_ids
        self.channel_keys = channel_keys
        self.device_totals: dict[int, float] = {}
        self.device_interval: dict[int, float] = {}
        self.channel_totals: dict[str, float] = {}
        self.channel_interval: dict[str, float] = {}
        self.energy_unit: str | None = None
        self.last_update: datetime | None = None
        self.time_zones: dict[int, ZoneInfo] = {}
        # Per device GID or channel key
        self.day_samples: dict[str, DaySample] = {}
        self._device_store = Store(hass, 1, f"{DOMAIN}_{entry_id}_devices.json")
        self._usage_store = Store(hass, 1, f"{DOMAIN}_{entry_id}_usage.json")

    async def restore_from_cache(self) -> None:
        """Restore cached data from disk."""
        # Restore devices
        cached_devices = await self._device_store.async_load()
        if cached_devices:
            self.devices = cached_devices
            self.device_ids = _device_ids_flat(cached_devices)
            self.channel_keys = _channel_keys(cached_devices)
            _LOGGER.debug("Restored %d devices from cache", len(self.devices))

        # Restore usage totals
        cached_usage = await self._usage_store.async_load()
        if cached_usage:
            self.device_totals = {
                int(k): float(v) for k, v in cached_usage.get("device", {}).items()
            }
            self.channel_totals = {
                str(k): float(v) for k, v in cached_usage.get("channel", {}).items()
            }
            self.day_samples = {
                str(k): DaySample(*v)
                for k, v in cached_usage.get("day_samples", {}).items()
            }
            self.energy_unit = cached_usage.get("energy_unit")
            _LOGGER.debug(
                "Restored usage from cache: %d devices, %d channels",
                len(self.device_totals),
                len(self.channel_totals),
            )

    async def persist_to_cache(self) -> None:
        """Persist current data to disk."""
        await self._device_store.async_save(self.devices)
        await self._usage_store.async_save(
            {
                "device": self.device_totals,
                "channel": self.channel_totals,
                "day_samples": self.day_samples,
                "energy_unit": self.energy_unit,
            }
        )
        _LOGGER.debug("Persisted data to cache")

    def count_day_usage(
        self, usage: dict[int, dict[str, float]], timestamp: datetime
    ) -> None:
        """Add to the totals from the usage since midnight."""

        def count(key: str, day: str, value: float) -> float:
            added, sample = count_day_usage(
                self.day_samples.get(key), day, value, timestamp.timestamp()
            )
            if sample is not None:
                self.day_samples[key] = sample
            return added

        for gid, channels in usage.items():
            if zone := self.time_zones.get(gid):
                local = timestamp.astimezone(zone)
            else:
                local = dt_util.as_local(timestamp)
            day = local.date().isoformat()
            for num, value in channels.items():
                key = f"{gid}:{num}"
                self._add(self.channel_totals, key, count(key, day, value))
            self._add(
                self.device_totals, gid, count(str(gid), day, device_usage(channels))
            )

    def count_minute_usage(
        self, usage: dict[int, dict[str, float]], elapsed: timedelta
    ) -> None:
        """Add to the totals from the last minute, for apps without usage_day.

        This is an estimate: the usage of the last minute stands for all the time
        since the last snapshot.
        """
        minutes = min(max(elapsed, timedelta(0)), MAX_ELAPSED) / timedelta(minutes=1)
        for gid, channels in usage.items():
            for num, value in channels.items():
                self._add(
                    self.channel_totals, f"{gid}:{num}", max(0.0, value) * minutes
                )
            self._add(
                self.device_totals, gid, max(0.0, device_usage(channels)) * minutes
            )
        # These would count the same energy again after an update of the app.
        self.day_samples.clear()

    @staticmethod
    def _add(totals: dict[Any, float], key: Any, energy: float) -> None:
        totals[key] = totals.get(key, 0.0) + energy


def _device_ids_flat(devices: list[dict]) -> list[int]:
    seen: set[int] = set()

    def walk(items: list[dict]):
        for dev in items:
            gid = dev.get("deviceGid")
            if gid is not None and gid not in seen:
                seen.add(int(gid))
            nested = dev.get("devices") or []
            if nested:
                walk(nested)

    walk(devices)
    return list(seen)


def _channel_keys(devices: list[dict]) -> list[str]:
    keys: set[str] = set()

    def walk(items: list[dict]):
        for dev in items:
            gid = dev.get("deviceGid")
            for ch in dev.get("channels") or []:
                num = ch.get("channelNum")
                if gid is not None and num is not None:
                    keys.add(f"{int(gid)}:{num}")
            nested = dev.get("devices") or []
            if nested:
                walk(nested)

    walk(devices or [])
    return list(keys)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    stored = hass.data.get(DOMAIN, {}).pop(entry.entry_id, {})
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    # Cancel persist task
    persist_task = stored.get("persist_task")
    if persist_task:
        persist_task.cancel()
        try:
            await persist_task
        except asyncio.CancelledError:
            pass

    # Unsubscribe from snapshots
    unsubscribe = stored.get("unsubscribe_snapshot")
    if unsubscribe:
        unsubscribe()

    # Close client
    client: EmporiaClient | None = stored.get("client")
    if client:
        await client.async_close()

    # Final cache persist
    state: EmporiaState | None = stored.get("state")
    if state:
        await state.persist_to_cache()

    return unload_ok
